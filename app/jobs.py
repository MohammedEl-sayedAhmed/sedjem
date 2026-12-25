"""Transcription jobs: one folder each under <storage>/jobs, and the background runner.

A job folder holds job.json (settings and status), audio.flac (16 kHz mono, used for every model
and for playback), transcript.json once done, and the engine's own output and log. A recording with
a picture also gets video.mp4 for the job page (app/video.py). Jobs go through prepare (convert the
recording) → queued → running → done / failed / cancelled. Local and hosted jobs have separate queues,
so an upload doesn't wait for a long local run; the video is made on its own thread meanwhile.

A branch (Runner.branch) is a job made from a version of another transcript of the same recording: it shares
the audio by hardlink like a re-run, and no model runs. A recording's main transcript has "main": true in
job.json (app/compare.py).

A job made from a YouTube link (source_url, app/youtube.py) is downloaded first, one at a time in the
order the jobs were added (a playlist's in playlist order): video.mp4, or only the sound as source.<ext> (also
when it was added with streaming, "stream": true, and its page plays the video from YouTube), and
captions.vtt when the video has captions made by people. Prepare then reads video.mp4 like any
recording, and a job with captions takes them as its transcript instead of going to a model. A job made from a
Google Drive link (source_url and drive_id, app/drive.py) downloads its file as source.<ext> in the same queue, and
from then on is an uploaded file. A finished YouTube job writes its files to the courses folder (app/courses.py).

A job sent to a paired computer (app/remote.py) has "remote": {"id", "name"} and kind "remote": it is prepared here,
then a queue of its own sends audio.flac there and brings the transcript back. Jobs that other computers send here are
kept apart from the library, in a store of their own (Joined), and run through the same local queue as the app's own.

A crash in a library that reads recordings ends the whole app. The try is in job.json before such work starts
(Runner.reading), so a job that the app died on is tried once more after a restart, and then given up (Runner.recover).
"""
import contextlib
import json
import os
import queue
import re
import shutil
import sys
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

import soundfile as sf

import recordings
import sysinfo

from . import courses, drive, engines, report, video, youtube
from .config import power_profile, replace_file, set_power_profile

ACTIVE = ("preparing", "queued", "running")
ID_RE = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{4}$")
TRIES = 2  # how often the app may die on a recording before it stops reading it by itself


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def read_json(path, tries=40):
    """A JSON file written by write_json, or None if it doesn't exist. On Windows a read fails while
    another thread is replacing the file, so a denied read is retried for up to about a second."""
    for i in range(tries):
        try:
            return json.loads(Path(path).read_text(encoding="utf-8"))
        except FileNotFoundError:
            if i >= 2:  # really missing (a replace can hide it for an instant)
                return None
        except (PermissionError, ValueError):
            pass
        time.sleep(0.025)
    return None


def write_json(path, data):
    tmp = Path(path).with_name(f"{Path(path).name}.{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    replace_file(tmp, path)


class Store:
    def __init__(self, storage):
        self.root = Path(storage) / "jobs"
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()

    def new_id(self):
        return datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]

    def dir(self, jid):
        if not ID_RE.match(jid or ""):
            raise KeyError(jid)
        return self.root / jid

    def get(self, jid):
        try:
            return read_json(self.dir(jid) / "job.json")
        except KeyError:
            return None

    def create(self, meta):
        with self.lock:
            (self.root / meta["id"]).mkdir(parents=True)
            write_json(self.root / meta["id"] / "job.json", meta)
        return meta

    def update(self, jid, **fields):
        with self.lock:
            meta = self.get(jid)
            if meta is None:
                return None
            meta.update(fields)
            write_json(self.dir(jid) / "job.json", meta)
            return meta

    def list(self):
        jobs = [self.get(p.name) for p in self.root.iterdir() if (p / "job.json").exists()]
        # newest first; the id (which starts with the time) settles ties, so the order doesn't depend on the folder listing
        return sorted((j for j in jobs if j), key=lambda j: (j["created"], j["id"]), reverse=True)

    def delete(self, jid):
        with self.lock:
            folder = self.dir(jid)
            for _ in range(20):  # Windows: a file still open (e.g. by the audio player) blocks deletion briefly
                shutil.rmtree(folder, ignore_errors=True)
                if not folder.exists():
                    return
                time.sleep(0.25)

    def transcript(self, jid):
        try:
            return read_json(self.dir(jid) / "transcript.json")
        except KeyError:
            return None

    def save_transcript(self, jid, data):
        write_json(self.dir(jid) / "transcript.json", data)


class Joined:
    """The app's own jobs and the jobs it runs for other computers (app/remote.py), as one store for the Runner. A job
    is in the store that has its folder, and a new one goes to the served store when it has "served". Listing gives the
    app's own only: jobs run for other computers are never in the library, and never run again after a restart."""

    def __init__(self, own, served):
        self.own, self.served = own, served
        self.root, self.lock = own.root, own.lock

    def of(self, jid):
        return self.served if ID_RE.match(jid or "") and (self.served.root / jid).is_dir() else self.own

    def create(self, meta):
        store, other = (self.served, self.own) if meta.get("served") else (self.own, self.served)
        if (other.root / meta["id"]).exists():  # an id is used once across both: drawn again (new_job)
            raise FileExistsError(meta["id"])
        return store.create(meta)

    def new_id(self):
        return self.own.new_id()

    def list(self):
        return self.own.list()

    def dir(self, jid):
        return self.of(jid).dir(jid)

    def get(self, jid):
        return self.of(jid).get(jid)

    def update(self, jid, **fields):
        return self.of(jid).update(jid, **fields)

    def delete(self, jid):
        return self.of(jid).delete(jid)

    def transcript(self, jid):
        return self.of(jid).transcript(jid)

    def save_transcript(self, jid, data):
        return self.of(jid).save_transcript(jid, data)


def probe_seconds(path):
    """Duration of any audio or video file, in seconds; None if unknown."""
    import av
    try:
        # nosem: request-path  # the user's file or a job's own, for its length
        with recordings.open_recording(path) as c:
            if c.duration:
                return c.duration / av.time_base
            s = next((s for s in c.streams if s.type == "audio"), None)
            return float(s.duration * s.time_base) if s is not None and s.duration and s.time_base else None
    except Exception:  # not a recording, or unreadable: the conversion reports the details
        return None


def convert(source, dest, on_progress, cancelled, limits=None):
    """Decode an audio or video file, in any of the formats of recordings (recordings.py), to 16 kHz mono FLAC with
    PyAV (the FFmpeg libraries that faster-whisper already ships), so no separate ffmpeg install is needed on any
    platform.
    limits, for a recording another computer sent (app/remote.py): {"format", "rate", "channels", "seconds"}: read only as
    that format, refused above that rate or number of channels, and stopped once that much is decoded (a few hundred KB
    of FLAC silence can stand for thousands of hours)."""
    import av
    limits = limits or {}
    tmp = dest.with_name(dest.stem + ".tmp.flac")
    try:
        with recordings.open_recording(source, format=limits.get("format")) as container:
            stream = next((s for s in container.streams if s.type == "audio"), None)
            if stream is None:
                raise engines.EngineError("the file has no audio track")

            def write(frames):
                for f in frames:
                    out.write(f.to_ndarray().reshape(-1))
            form = resampler = None
            last, decoded = 0.0, 0.0  # seconds decoded, counted from the samples (a frame's time can be missing)
            with sf.SoundFile(str(tmp), "w", samplerate=16000, channels=1, subtype="PCM_16", format="FLAC") as out:
                for frames in recordings.packets(container, stream):  # (none for a damaged packet)
                    if cancelled():
                        raise engines.Cancelled()
                    for frame in frames:
                        if form != recordings.form(frame):  # the first one, or a change, as in a file joined from two
                            if frame.sample_rate > limits.get("rate", float("inf")) \
                                    or frame.layout.nb_channels > limits.get("channels", float("inf")):
                                raise engines.EngineError("the recording has too high a rate or too many channels")
                            if resampler:
                                write(resampler.resample(None))
                            form, resampler = recordings.form(frame), av.AudioResampler(format="s16", layout="mono", rate=16000)
                        decoded += frame.samples / (frame.sample_rate or 16000)
                        if decoded > limits.get("seconds", float("inf")):
                            raise engines.EngineError(f"the recording is longer than {limits['seconds'] / 3600:g} hours")
                        write(resampler.resample(frame))
                        if frame.time is not None and time.time() - last > 0.5:
                            last = time.time()
                            on_progress(frame.time)
                if resampler:
                    write(resampler.resample(None))
            if not decoded:  # (with limits: the forced demuxer reads nothing from a file of another format)
                raise engines.EngineError("the recording has no FLAC audio" if limits else "the recording is empty")
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    replace_file(tmp, dest)


# What yt-dlp leaves of a download that didn't finish: source.<ext>.part (or .ytdl), and the parts of one made of
# fragments. An upload is source.<ext> alone, so an uploaded file named x.part still counts.
PARTIAL = re.compile(r"source\.[^.]+\.(?:part|ytdl)\b.*")


def source_file(folder):
    """The recording put in a job's folder, source.<ext> (an upload or a download), or None. A download that
    didn't finish doesn't count, so the job downloads again (yt-dlp resumes the part) instead of reading it."""
    return next((p for p in sorted(Path(folder).glob("source.*")) if not PARTIAL.fullmatch(p.name)), None)


def link_or_copy(src, dst):
    try:
        os.link(src, dst)  # same file on disk, no extra space
    except OSError:
        shutil.copy2(src, dst)


def note(folder, text):
    """A line in the job's log (log.txt)."""
    try:
        with open(Path(folder) / "log.txt", "a", encoding="utf-8") as f:
            f.write(f"{now()} {text}\n")
    except OSError:  # the job was deleted meanwhile
        pass


def lower_priority():
    """Let the transcription have the processor first: the calling thread, and the encoder's threads it
    starts, run at a lower priority (Linux, where a thread's niceness is its own; elsewhere unchanged)."""
    if sys.platform.startswith("linux"):
        try:
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 10)
        except (AttributeError, OSError):
            pass


class Runner:
    def __init__(self, store, cfg, gpus=None, ended=None):
        self.store, self.cfg = store, cfg
        self.gpus = gpus or (lambda: None)  # the graphics cards the app found, for the job details
        self.on_end = ended or (lambda job, lines, stage: None)  # the anonymous usage counts (app/usage.py)
        self.queues = {"download": queue.Queue(), "prepare": queue.Queue(), "video": queue.Queue(), "local": queue.Queue(),
                       "hosted": queue.Queue(), "remote": queue.Queue()}
        self.remote = None  # app/remote.py's Remote, which sends jobs to paired computers (set by the app)
        self.cancelled = set()
        self.procs = {}  # job id -> running transcribe.py process
        self.videos = set()  # jobs whose video.mp4 is waiting or being made
        self.making = None  # the one being made
        self.unwanted = set()  # jobs whose video should stop (the job is being deleted)
        self.turn = threading.Condition()  # guards the next two (reading)
        self.busy = {}  # (job id, field) being read now -> how often the app died on it before
        self.closing = False
        self.saved_profile = None
        for name, fn in (("download", self.download), ("prepare", self.prepare), ("video", self.make_video),
                         ("local", self.work), ("hosted", self.work), ("remote", self.send)):
            threading.Thread(target=self.loop, args=(name, fn), daemon=True, name=f"sedjem-{name}").start()

    # ---- queueing -----------------------------------------------------------------------------
    @staticmethod
    def downloaded(folder):
        """Whether a YouTube or Drive job's file is there, as it was downloaded or already prepared."""
        return any((folder / n).exists() for n in ("audio.flac", "video.mp4")) or source_file(folder) is not None

    def submit(self, jid):
        job, folder = self.store.get(jid), self.store.dir(jid)
        if job and job.get("source_url") and not self.downloaded(folder):  # a YouTube or Drive job
            self.store.update(jid, status="preparing", stage="waiting-download", error=None)
            self.queues["download"].put(jid)
            return
        self.store.update(jid, status="preparing", stage="waiting")
        self.queues["prepare"].put(jid)

    def recover(self):
        """After a restart: requeue jobs that were waiting (a playlist's in playlist order); mark the ones that
        were running. A job that the app died on TRIES times (reading) isn't read again, so that the app can stay
        open: it fails, or only its video is given up when it was the video's turn."""
        order = lambda j: (j["created"], (j.get("course") or {}).get("index") or 0, j["id"])
        for job in sorted(self.store.list(), key=order):
            if job["status"] in ("preparing", "queued") and (job.get("prepare_tries") or 0) >= TRIES:
                self.store.update(job["id"], status="failed", stage=None, done=None, total=None, finished=now(),
                                  video_prep=None, error="Sedjem closed twice while it read this file, so it stopped "
                                                         "trying. You can try again, or delete it.")
                self.ended(job["id"], stage="read")
                continue
            if (job.get("video_tries") or 0) >= TRIES:
                job = self.skip_video(job)
            if job["status"] in ("preparing", "queued"):
                self.submit(job["id"])  # and prepare queues its video again if it wasn't finished
                continue
            if job["status"] == "running":
                self.store.update(job["id"], status="interrupted", stage=None,
                                  error="The app was closed while this was running.")
            if job.get("video_prep"):
                self.queue_video(job["id"])

    def cancel(self, jid):
        first = jid not in self.cancelled
        self.cancelled.add(jid)
        job = self.store.get(jid)
        if job and job["status"] in ("preparing", "queued"):
            self.store.update(jid, status="cancelled", stage=None, finished=now())
        if first and job and job["status"] in ACTIVE:  # cancelled by the user (once, however often it is asked)
            self.ended(jid, stage="cancelled")

    @contextlib.contextmanager
    def reading(self, jid, field):
        """Around the work that reads a recording in this process, where a crash in a native library ends the app and
        nothing runs after it. The try is counted in job.json (field) before the work starts, and the count is taken out
        however the work ends, so a count that a restart finds is of the times the app died in it. A job with a count is
        read alone: if the app dies again, it was this job and not the one next to it. Without the count on disk, the
        work doesn't start."""
        tries = 0

        def ready():  # (the count is read each time: Try again may have taken it out meanwhile)
            nonlocal tries
            tries = (self.store.get(jid) or {}).get(field) or 0
            return not self.closing and not (self.busy if tries else any(self.busy.values()))
        with self.turn:
            self.turn.wait_for(ready)
            if self.store.update(jid, **{field: tries + 1}) is None:
                raise engines.EngineError("the job could not be read")
            self.busy[jid, field] = tries
        try:
            yield
        finally:
            with self.turn:
                del self.busy[jid, field]
                self.turn.notify_all()
                self.store.update(jid, **{field: None})

    def shutdown(self):
        """A proper exit: the recordings being read now don't count as tries that the app died in, and no other is
        started. Stop running local models (they run in their own process group)."""
        with self.turn:
            self.closing = True
            for (jid, field), tries in self.busy.items():
                with contextlib.suppress(OSError):  # a full disk must not keep the models below running
                    self.store.update(jid, **{field: tries or None})
        for jid, proc in list(self.procs.items()):
            self.cancelled.add(jid)
            engines.stop(proc)

    def loop(self, name, fn):
        while True:
            jid = self.queues[name].get()
            try:
                fn(jid, name)
            except Exception as e:  # never let one job kill the worker
                if name != "video":  # (the video is extra: make_video says why it has none)
                    why = str(e) if isinstance(e, engines.EngineError) else f"{type(e).__name__}: {e}"
                    self.store.update(jid, status="failed", stage=None, error=why, finished=now())
                    self.ended(jid, stage={"prepare": "read", "local": "model", "remote": "model"}.get(name, name))

    def ended(self, jid, lines=None, stage=None):
        """A job finished, failed or was cancelled: the usage counts take their numbers from it (app/usage.py).
        stage: where a failed job stopped (read, model, hosted or download), or "cancelled"."""
        try:
            self.on_end(self.store.get(jid), lines, stage)
        except Exception:  # noqa: BLE001 — counting is never a reason for a job to fail
            pass

    # ---- steps ----------------------------------------------------------------------------------
    def source(self, job, folder):
        """The recording a job is made from: a file used in place, an upload (source.*), or a video.mp4
        put in the folder before (a download); None once an upload has been deleted."""
        if job.get("source_path"):
            found = Path(job["source_path"])
        else:
            found = source_file(folder) or folder / video.NAME
        return found if found.is_file() else None

    def drop_upload(self, job, source):
        """Delete an uploaded recording once audio.flac (and the video) are made from it, unless kept (never one that
        another computer sent)."""
        if source and not job.get("source_path") and source.name != video.NAME \
                and (not self.cfg.keep_original or job.get("served")):
            source.unlink(missing_ok=True)

    def download(self, jid, _):
        """Download a YouTube job's video (app/youtube.py), or a Drive job's file (app/drive.py), then hand it to
        prepare."""
        job = self.store.get(jid)
        if not job or job["status"] == "cancelled" or jid in self.cancelled:
            return
        if job["status"] != "preparing" or self.downloaded(self.store.dir(jid)):  # twice in the queue (see read)
            return
        self.store.update(jid, status="preparing", stage="downloading", done=0, total=None, error=None)
        last = [0.0]

        def progress(done, total):
            if time.time() - last[0] > 0.5:
                last[0] = time.time()
                self.store.update(jid, done=done, total=total)

        site, name = (drive, "Google Drive") if job.get("drive_id") else (youtube, "YouTube")
        # YouTube's video and sound are joined in this process (a Drive file is only saved)
        joining = {} if job.get("drive_id") else {"joining": lambda: self.reading(jid, "prepare_tries")}
        try:
            got = site.download(self.cfg, job, self.store.dir(jid), progress, lambda: jid in self.cancelled, **joining)
        except engines.Cancelled:
            return
        except (youtube.YouTubeError, drive.DriveError) as e:
            self.store.update(jid, status="failed", stage=None, done=None, total=None, error=f"{name}: {e}",
                              finished=now())
            self.ended(jid, stage="download")
            return
        if jid in self.cancelled or self.store.get(jid) is None:  # cancelled or deleted meanwhile
            return
        self.store.update(jid, stage="waiting", done=None, total=None, **got)
        self.queues["prepare"].put(jid)

    def prepare(self, jid, _):
        with self.reading(jid, "prepare_tries"):  # (it may wait here, so a cancel is looked for inside)
            self.read(jid)

    def read(self, jid):
        """Convert the recording to 16 kHz mono FLAC (used by every model and for playback), and queue the
        making of video.mp4 when it has a picture."""
        job = self.store.get(jid)
        if not job or job["status"] == "cancelled" or jid in self.cancelled:
            if job and job.get("served"):  # another computer's recording isn't kept for a job that won't run
                self.drop_upload(job, self.source(job, self.store.dir(jid)))
            return
        if job["status"] != "preparing":  # cancelled while it waited and tried again, it is in the queue twice
            return
        folder = self.store.dir(jid)
        audio, movie = folder / "audio.flac", folder / video.NAME
        source = self.source(job, folder)
        if not audio.exists():
            if not source:
                raise engines.EngineError("the recording is missing")
            total = probe_seconds(source)
            self.store.update(jid, status="preparing", stage="converting", done=0, total=total,
                              source=sysinfo.recording(source, job.get("source_name")))  # before an upload is deleted
            from . import remote  # imported here because it uses this module
            limits = {"format": "flac", "rate": remote.MAX_RATE, "channels": remote.MAX_CHANNELS,
                      "seconds": remote.LONGEST_HOURS * 3600} if job.get("served") else None
            try:
                convert(source, audio, lambda t: self.store.update(jid, done=t), lambda: jid in self.cancelled, limits)
            except engines.Cancelled:
                if job.get("served"):  # cancelled while converting: another computer's recording isn't kept
                    self.drop_upload(job, source)
                return
            except engines.EngineError:
                raise
            except recordings.NotARecording as e:  # a playlist, or another kind of file: it says so itself
                raise engines.EngineError(str(e))
            except Exception as e:
                raise engines.EngineError(f"could not read the recording: {e}")
        if movie.exists():  # made before, or downloaded with the recording
            if not job.get("video"):
                self.store.update(jid, video=video.size(movie))
        elif source and not job.get("video_skipped") and video.has_picture(source):
            self.queue_video(jid)  # made next to the transcription; the upload is deleted after it
        if jid not in self.videos:
            self.drop_upload(job, source)
        info = sf.info(str(audio))
        model = self.cfg.models.get(job["model"])
        if model is None and not job.get("captions") and job.get("kind") != "remote":  # (a paired computer's model)
            raise engines.EngineError(f"unknown model {job['model']}")
        from .compare import try_fingerprint  # the same recording added again joins this one's group
        ready = {"done": None, "total": None, "audio_s": round(info.duration, 2), "queued": now(),
                 "fingerprint": job.get("fingerprint") or try_fingerprint(audio)}
        if job.get("captions"):  # captions made by people: they are the transcript, and no model runs
            return self.finish_captions(jid, ready)
        self.store.update(jid, status="queued", stage=None, **ready)
        self.queues["remote" if job.get("kind") == "remote" else model["kind"]].put(jid)

    def finish_captions(self, jid, fields):
        """A YouTube job with captions made by people: its transcript is the captions, with one speaker."""
        try:
            lines = youtube.captions_transcript(self.store.dir(jid))
        except (OSError, ValueError) as e:
            raise engines.EngineError(f"could not read the captions: {e}")
        self.store.save_transcript(jid, {"lines": lines, "edited": False, "model": youtube.CAPTIONS_MODEL})
        self.store.update(jid, status="done", stage=None, started=now(), finished=now(), error=None,
                          model=youtube.CAPTIONS_MODEL, model_title=youtube.CAPTIONS_TITLE, kind="captions",
                          engine=None, app_version=report.__version__, **fields)
        from . import history  # imported here because it uses this module's helpers
        history.current(self.store, jid, self.cfg)  # version 0: the captions as YouTube has them
        courses.try_refresh(self.store, self.cfg, self.store.get(jid))
        self.ended(jid)

    def work(self, jid, kind):
        job = self.store.get(jid)
        if not job or job["status"] != "queued" or jid in self.cancelled:
            return
        model = self.cfg.models[job["model"]]
        folder = self.store.dir(jid)
        self.store.update(jid, status="running", stage="starting", started=now(), done=None, total=None,
                          error=None, elapsed=None, **report.run_facts(self.cfg, model, self.gpus()))
        t0 = time.time()
        last_write = [0.0]

        def on_progress(state):
            if time.time() - last_write[0] > 0.4 or state.get("stage") != "transcribing":
                last_write[0] = time.time()
                self.store.update(jid, stage=state.get("stage"), done=state.get("done"), total=state.get("total"),
                                  elapsed=round(time.time() - t0, 1))

        def cancelled():
            return jid in self.cancelled

        try:
            if kind == "local":
                self.performance(True)
                self.store.update(jid, power=power_profile())  # the estimates compare like with like
                result = engines.run_local(self.cfg, model, folder, job, on_progress, cancelled,
                                           register=lambda p: self.procs.__setitem__(jid, p))
            else:
                result = engines.run_hosted(self.cfg, model, folder, job, on_progress, cancelled)
            took = time.time() - t0
            self.store.save_transcript(jid, {"lines": result["lines"], "edited": False, "model": job["model"]})
            self.store.update(jid, status="done", stage=None, done=None, total=None, finished=now(),
                              seconds=round(took, 1), rtf=round(took / max(1e-6, job.get("audio_s") or 1), 3),
                              **result.get("meta", {}))
            from . import history  # imported here because it uses this module's helpers
            history.current(self.store, jid, self.cfg)  # starts the history: version 0 is the model's output
            courses.try_refresh(self.store, self.cfg, self.store.get(jid))  # a YouTube job's files
            self.ended(jid, result["lines"])
        except engines.Cancelled:
            self.store.update(jid, status="cancelled", stage=None, finished=now())
        except Exception as e:
            self.store.update(jid, status="failed", stage=None, error=str(e) or type(e).__name__, finished=now())
            self.ended(jid, stage="model" if kind == "local" else "hosted")
        finally:
            self.procs.pop(jid, None)
            self.cancelled.discard(jid)
            if kind == "local" and self.queues["local"].empty():
                self.performance(False)

    def send(self, jid, _):
        """Run a job on the paired computer it is for (app/remote.py). If that computer doesn't answer when the job
        starts, it runs here instead when the same model is here, and says so; a computer that stops answering later
        fails the job with that offer, and nothing switches by itself midway."""
        from . import remote  # imported here because it uses this module
        job = self.store.get(jid)
        if not job or job["status"] != "queued" or jid in self.cancelled:
            return
        folder, name = self.store.dir(jid), (job.get("remote") or {}).get("name") or "the other computer"
        self.store.update(jid, status="running", stage="starting", started=now(), done=None, total=None, error=None,
                          elapsed=None, remote_lost=None)
        t0 = time.time()
        last_write = [0.0, None]

        def on_progress(state):
            if time.time() - last_write[0] > 0.4 or state.get("stage") != last_write[1]:
                last_write[:] = [time.time(), state.get("stage")]
                self.store.update(jid, stage=state.get("stage"), done=state.get("done"), total=state.get("total"),
                                  elapsed=state.get("elapsed") if state.get("elapsed") is not None else round(time.time() - t0, 1))

        try:
            note(folder, f"Sending it to {name}.")
            result = self.remote.send(job, folder, on_progress, lambda: jid in self.cancelled)
        except remote.Unreachable as e:
            note(folder, f"{name} didn't answer: {e}.")
            model = self.cfg.models.get(job["model"])
            if model and model["kind"] == "local" and self.cfg.availability(model)[0]:
                self.store.update(jid, status="queued", stage=None, started=None, elapsed=None, kind="local",
                                  model_title=model["title"], remote={**job["remote"], "fallback": True},
                                  remote_note=f"{name} didn't answer when this started, so it ran on this computer")
                self.queues["local"].put(jid)
                return
            self.store.update(jid, status="failed", stage=None, done=None, total=None, finished=now(),
                              error=f"{name} didn't answer ({e}), and {job.get('model_title') or job['model']} isn't "
                                    f"installed on this computer, so it couldn't run here instead. Try again once {name} "
                                    f"is on, or download the model in Settings.")
            self.ended(jid, stage="model")
        except engines.Cancelled:
            self.store.update(jid, status="cancelled", stage=None, finished=now())
        except Exception as e:
            note(folder, f"Stopped: {e}.")
            self.store.update(jid, status="failed", stage=None, done=None, total=None, finished=now(),
                              error=str(e) or type(e).__name__, remote_lost=isinstance(e, remote.Lost) or None)
            self.ended(jid, stage="model")
        else:
            took = time.time() - t0
            self.store.save_transcript(jid, {"lines": result["lines"], "edited": False, "model": job["model"]})
            self.store.update(jid, status="done", stage=None, done=None, total=None, finished=now(),
                              seconds=round(took, 1), rtf=round(took / max(1e-6, job.get("audio_s") or 1), 3),
                              **result["meta"])
            note(folder, f"The transcript came back from {name}.")
            from . import history  # imported here because it uses this module's helpers
            history.current(self.store, jid, self.cfg)  # version 0 is the model's output, as for a job run here
            self.ended(jid, result["lines"])
        finally:
            self.cancelled.discard(jid)

    def performance(self, on):
        """With performance_while_running: switch to the performance profile while local jobs run. Switching
        back doesn't depend on the setting, which may have been turned off in the meantime."""
        if on and self.saved_profile is None and self.cfg.setting("performance_while_running"):
            current = power_profile()
            if current and current != "performance" and set_power_profile("performance"):
                self.saved_profile = current
        elif not on and self.saved_profile:
            set_power_profile(self.saved_profile)
            self.saved_profile = None

    # ---- the video on the job page (app/video.py) --------------------------------------------------
    def queue_video(self, jid):
        if jid not in self.videos:
            self.videos.add(jid)
            seconds = ((self.store.get(jid) or {}).get("source") or {}).get("duration")
            self.store.update(jid, video_prep={"done": None, "total": seconds})
            self.queues["video"].put(jid)

    def skip_video(self, job):
        """Give up the video of a job that the app died on while making it: the job goes on without. Returns the job."""
        folder, why = self.store.dir(job["id"]), "Sedjem closed twice while it made the video"
        note(folder, f"No video on the job page: {why}.")
        if (folder / "audio.flac").exists():  # else the recording is still to be read
            self.drop_upload(job, self.source(job, folder))
        return self.store.update(job["id"], video_skipped=why, video_prep=None, video_tries=None) or job

    def make_video(self, jid, _):
        try:
            with self.reading(jid, "video_tries"):
                self.write_video(jid)
        finally:
            self.videos.discard(jid)
            self.unwanted.discard(jid)

    def write_video(self, jid):
        """Make video.mp4 while the transcription goes on (at a lower priority, so it isn't slowed much).
        The job never fails over it: without a video, video_skipped says why."""
        lower_priority()
        source, self.making = None, jid
        try:
            job = self.store.get(jid)
            if not job or jid in self.unwanted:
                return
            folder = self.store.dir(jid)
            source = self.source(job, folder)
            total = (job.get("video_prep") or {}).get("total")
            result = {"video": None, "video_skipped": "the recording was no longer there to make the video from"}
            if source:
                try:
                    shown = video.make(source, folder / video.NAME,
                                       lambda t: self.store.update(jid, video_prep={"done": round(t, 1), "total": total}),
                                       lambda: jid in self.unwanted)
                    result = {"video": shown, "video_skipped": None if shown else "the recording has no picture"}
                except video.Skipped as e:
                    result["video_skipped"] = str(e)
                except engines.Cancelled:
                    return
                except Exception as e:  # noqa: BLE001 — a damaged or unusual file: the transcript is still made
                    result["video_skipped"] = f"the video could not be converted ({type(e).__name__}: {e})"
            if result["video_skipped"]:
                note(folder, f"No video on the job page: {result['video_skipped']}.")
            self.store.update(jid, video_prep=None, **result)
            if result["video"]:
                self.share_video(jid)
        finally:
            job = None if jid in self.unwanted else self.store.get(jid)
            if job:
                self.drop_upload(job, source)
            self.making = None

    def share_video(self, jid):
        """Give the new video to the jobs run again on this recording while it was being made."""
        for job in self.store.list():
            dst = self.store.dir(job["id"]) / video.NAME
            if job.get("rerun_of") == jid and not dst.exists() and not job.get("video"):
                link_or_copy(self.store.dir(jid) / video.NAME, dst)
                self.store.update(job["id"], video=self.store.get(jid).get("video"), video_prep=None)
                self.share_video(job["id"])

    def stop_video(self, jid, wait=15):
        """Stop making a job's video, before the job is deleted (a video still waiting is skipped)."""
        if jid in self.videos:
            self.unwanted.add(jid)
        end = time.time() + wait
        while self.making == jid and time.time() < end:
            time.sleep(0.05)

    # ---- new jobs ---------------------------------------------------------------------------------
    def rerun(self, jid, model_id, options, **extra):
        """A new job on the same audio (and video) with another model or other options (extra: for a paired computer,
        its "remote", "kind" and "model_title", as POST /api/jobs gives them)."""
        old = self.store.get(jid)
        folder = self.store.dir(jid)
        shown = old.get("video") if (folder / video.NAME).exists() else None
        link_fields = {k: old[k] for k in ("source_url", "youtube_id", "drive_id", "course", "stream")
                       if old.get(k)}  # still the lecture
        new = self.new_job(title=old["title"], source_name=old.get("source_name"), model_id=model_id,
                           options=options, rerun_of=jid, source=old.get("source"),  # the same recording
                           fingerprint=old.get("fingerprint"), **({"video": shown} if shown else {}), **link_fields,
                           **extra)
        for name in ("audio.flac", video.NAME):
            if name == "audio.flac" or shown:
                link_or_copy(folder / name, self.store.dir(new["id"]) / name)
        self.submit(new["id"])
        return self.store.get(new["id"])

    def branch(self, jid, n, name, before=None):
        """A new transcript of the same recording that starts as version n of this one: its title, speaker names
        and lines, with the audio (and video) shared by hardlink as in rerun. No model runs: it is done at once.
        Its version 0 is that copy, of kind "branch", and job.json says where it came from in "branch": {"name",
        "from": {"id", "version"}}. It joins the group through rerun_of and the fingerprint. before(new id) runs
        once its folder is ready and before job.json is written, so the job is listed only when it is whole.
        Raises KeyError when there is no version n."""
        from . import history  # imported here because it uses this module's helpers
        with history.locked(self.store, jid):  # the version and the job as they are now
            old = self.store.get(jid)
            state = history.contents(self.store, jid, n, self.cfg) if old else None
        if state is None:
            raise KeyError(n)
        folder = self.store.dir(jid)
        shown = old.get("video") if (folder / video.NAME).exists() else None
        at = now()
        meta = {"title": state["title"], "source_name": old.get("source_name"), "created": at,
                **{k: old.get(k) for k in ("model", "model_title", "kind", "options", "source", "audio_s", "fingerprint")},
                "status": "done", "stage": None, "speaker_names": state["speaker_names"], "rerun_of": jid,
                "started": at, "finished": at, "branch": {"name": name, "from": {"id": jid, "version": n}},
                **{k: old[k] for k in ("source_url", "youtube_id", "drive_id", "course", "captions", "stream")
                   if old.get(k)},  # still the lecture
                **({"video": shown} if shown else {})}
        for _ in range(50):  # an id that is taken is drawn again, as in new_job
            new = self.store.new_id()
            try:
                (self.store.root / new).mkdir()
                break
            except FileExistsError:
                continue
        else:
            raise RuntimeError("no free id for a new job")
        dest = self.store.dir(new)
        try:
            for name_ in ("audio.flac", video.NAME):
                if name_ == "audio.flac" or shown:
                    link_or_copy(folder / name_, dest / name_)
            self.store.save_transcript(new, {"lines": state["lines"], "edited": False, "model": old.get("model")})
            label = (old.get("branch") or {}).get("name") or old.get("model_title") or old.get("model")
            history.start_branch(self.store, new, state, {"id": jid, "version": n},
                                 f"Branched from {label}, version {n}", at)
            if before:
                before(new)
            write_json(dest / "job.json", {"id": new, **meta})
        except BaseException:
            shutil.rmtree(dest, ignore_errors=True)
            raise
        return self.store.get(new)

    def new_job(self, title, source_name, model_id, options, **extra):
        # a job for a paired computer names that computer's model, which needn't be here (extra has its title)
        model = {"title": model_id, "kind": "remote"} if extra.get("kind") == "remote" else self.cfg.models[model_id]
        for _ in range(50):  # a playlist adds many jobs in the same second: an id that is taken is drawn again
            meta = {"id": self.store.new_id(), "title": title, "source_name": source_name, "created": now(),
                    "model": model_id, "model_title": model["title"], "kind": model["kind"], "options": options,
                    "status": "preparing", "stage": "waiting", "speaker_names": {}, **extra}
            try:
                return self.store.create(meta)
            except FileExistsError:
                continue
        raise RuntimeError("no free id for a new job")
