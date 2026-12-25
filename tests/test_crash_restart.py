"""Tests that a recording that stops the whole app can't keep it from opening (app/jobs.py: Runner.reading and
Runner.recover). A library that crashes ends the process with nothing run after it, so these tests start the app in
processes of their own, on a data folder of their own, and a stand-in for the decoder ends the process for real.
Run: .venv/bin/python -m unittest discover -s tests -p "test_crash_restart.py" -v
"""
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import engines, jobs, video, youtube  # noqa: E402
from app.config import Config  # noqa: E402
from app.jobs import Runner, Store, now, read_json  # noqa: E402
from app.server import App, make_server  # noqa: E402
from media import make_clip  # noqa: E402

DIED = 70  # the exit code of a process that its decoder ended

# One start of the app: the real server, store and runner, which take up the jobs in the data folder. A file named
# crash.* ends the process when it is read, and one named film.* when its video is made; the hosted service answers at
# once. Exits with 0 when no job is left to work on and the server still answers.
START = """
import os, sys, threading, time, urllib.error, urllib.request
from pathlib import Path
from app import engines, jobs, video
from app.config import Config
from app.server import App, make_server

home, slow = Path(sys.argv[1]), threading.Event()
real = jobs.convert

def convert(source, dest, *rest):
    if source.stem == "crash":
        os._exit(70)
    if source.stem == "slow":
        slow.set()
        time.sleep(0.6)
    return real(source, dest, *rest)

def make(source, dest, *rest):
    if (home / "next-to-slow").exists():  # at the first start: the video ends the app while slow.wav is being read
        (home / "next-to-slow").unlink()
        slow.wait(30)
    elif slow.is_set() or (home / "after-the-transcript").exists():
        # only once the transcript is there: when slow.wav went first, its job could be running otherwise
        while any(j["status"] != "done" for j in app_store.list()):
            time.sleep(0.02)
    os._exit(70)

jobs.convert, video.make = convert, make
engines.run_hosted = lambda *a, **k: {"lines": [{"start": 0.0, "end": 1.0, "text": "hello", "speaker": "1"}]}
App.probe_gpu = lambda self: None
app_store = jobs.Store(home / "app_data")
server, app = make_server(Config(home=home), port=0)
threading.Thread(target=server.serve_forever, daemon=True).start()
end = time.time() + 60
while app.runner.videos or any(j["status"] in jobs.ACTIVE for j in app.store.list()):
    if time.time() > end:
        sys.exit("still working: " + repr(app.store.list()))
    time.sleep(0.02)
try:
    urllib.request.urlopen(f"http://127.0.0.1:{server.server_address[1]}/api/status", timeout=10)
except urllib.error.HTTPError as e:  # it answers: this request just has no secret
    assert e.code in (401, 403), e
app.runner.shutdown()
"""


class InAFolder(unittest.TestCase):
    """A data folder with jobs in it, as an app that was closed leaves them."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="sedjem-crash-"))
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.store = Store(self.home / "app_data")
        self.count = 0

    def tone(self, name):
        path = self.home / name
        sf.write(path, (0.2 * np.sin(np.arange(16000) / 5)).astype(np.float32), 16000)
        return path

    def add(self, source=None, upload=False, **fields):
        """A job waiting to be prepared, for a file read in place or copied into its folder; its id."""
        self.count += 1
        jid = f"20260101-0000{self.count:02}-abcd"
        meta = {"id": jid, "title": jid, "created": f"2026-01-01T00:00:{self.count:02}+00:00", "model": "elevenlabs",
                "model_title": "Scribe", "kind": "hosted",
                "options": {"speakers": "auto", "language": "ar", "prompt": ""},
                "status": "preparing", "stage": "waiting", "speaker_names": {}, **fields}
        if source and not upload:
            meta["source_path"] = str(source)
        self.store.create(meta)
        if upload:
            shutil.copy(source, self.store.dir(jid) / f"source{source.suffix}")
        return jid

    def start(self):
        """Start the app in a process of its own and wait for it to end: its exit code."""
        done = subprocess.run([sys.executable, "-c", START, str(self.home)], cwd=ROOT, capture_output=True, text=True,
                              env={**os.environ, "PYTHONIOENCODING": "utf-8"}, encoding="utf-8", errors="replace",
                              timeout=120)
        self.assertIn(done.returncode, (0, DIED), done.stderr[-2000:])
        return done.returncode


class TheAppDied(InAFolder):
    def test_a_recording_that_stops_the_app_twice_is_not_read_again(self):
        bad, waiting = self.add(self.tone("crash.wav")), self.add(self.tone("fine.wav"))
        self.assertEqual(self.start(), DIED)
        self.assertEqual(self.store.get(bad)["status"], "preparing", "tried once more")
        self.assertEqual(self.start(), DIED)
        self.assertFalse(self.store.get(waiting).get("prepare_tries"), "a job that only waited isn't blamed")
        self.assertEqual(self.start(), 0, "the third start stays open")
        job = self.store.get(bad)
        self.assertEqual((job["status"], job["stage"]), ("failed", None))
        self.assertIn("Sedjem closed twice while it read this file", job["error"])
        self.assertTrue(job["finished"])
        self.assertEqual(self.store.get(waiting)["status"], "done")
        self.assertEqual(self.store.transcript(waiting)["lines"][0]["text"], "hello")
        self.assertEqual(self.start(), 0, "and so does the next")

    def test_a_video_that_stops_the_app_is_given_up_and_the_transcript_stays(self):
        (self.home / "after-the-transcript").touch()
        jid = self.add(make_clip(self.home / "film.mp4", seconds=1), upload=True)
        self.assertEqual([self.start(), self.start(), self.start()], [DIED, DIED, 0])
        job, folder = self.store.get(jid), self.store.dir(jid)
        self.assertEqual(job["status"], "done")
        self.assertEqual(self.store.transcript(jid)["lines"][0]["text"], "hello")
        self.assertIsNone(job["video_prep"])
        self.assertEqual(job["video_skipped"], "Sedjem closed twice while it made the video")
        self.assertIn("No video on the job page: Sedjem closed twice", (folder / "log.txt").read_text(encoding="utf-8"))
        self.assertFalse(list(folder.glob("source.*")), "the upload is deleted, as when the video can't be made")

    def test_a_recording_read_next_to_the_one_that_stops_the_app_is_not_given_up(self):
        (self.home / "next-to-slow").touch()
        audio = self.tone("fine.wav")
        film = self.add(make_clip(self.home / "film.mp4", seconds=1), status="done", stage=None,
                        video_prep={"done": None, "total": 1.0})
        shutil.copy(audio, self.store.dir(film) / "audio.flac")
        slow = self.add(self.tone("slow.wav"))
        self.assertEqual(self.start(), DIED)
        self.assertEqual([self.store.get(film).get("video_tries"), self.store.get(slow).get("prepare_tries")], [1, 1],
                         "both were being read, else this test doesn't test what it says")
        self.assertEqual([self.start(), self.start()], [DIED, 0])
        self.assertEqual(self.store.get(slow)["status"], "done")
        self.assertIn("closed twice", self.store.get(film)["video_skipped"])

    @unittest.skipIf(os.name == "nt", "Windows ends a process without a signal")
    def test_a_logout_a_shutdown_and_a_closed_terminal_are_not_crashes(self):
        """Linux sends these signals, and the app still ends by them."""
        code = ("import sys, time\nfrom pathlib import Path\nfrom app import jobs\nfrom app.config import Config\n"
                "from app.server import App, make_server\n"
                "home = Path(sys.argv[1])\n"
                "jobs.convert = lambda *a: ((home / 'reading').touch(), time.sleep(60))\n"
                "App.probe_gpu = lambda self: None\n"
                "server, app = make_server(Config(home=home), port=0)\n"
                "app.end_on_signal()\n(home / 'up').touch()\nserver.serve_forever()\n")
        jid, marks = self.add(self.tone("fine.wav"), prepare_tries=1), [self.home / "reading", self.home / "up"]
        for number in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=number.name):
                proc = subprocess.Popen([sys.executable, "-c", code, str(self.home)], cwd=ROOT)
                self.addCleanup(lambda p=proc: p.poll() is None and p.kill())
                end = time.time() + 60
                while not all(m.exists() for m in marks) and time.time() < end:
                    time.sleep(0.05)
                self.assertEqual(self.store.get(jid)["prepare_tries"], 2)
                proc.send_signal(number)
                self.assertEqual(proc.wait(timeout=30), -number)
                self.assertEqual(self.store.get(jid)["prepare_tries"], 1, "only the crash before it still counts")
                for m in marks:
                    m.unlink()


class Tries(InAFolder):
    """The count itself, with the runner in this process."""

    def runner(self):
        r = Runner(self.store, Config(home=self.home))
        self.addCleanup(r.shutdown)
        return r

    def until(self, ready, what):
        end = time.time() + 20
        while time.time() < end:
            if ready():
                return
            time.sleep(0.01)
        self.fail(f"{what}: {self.store.list()}")

    def test_the_count_is_on_disk_while_a_recording_is_read_and_gone_after(self):
        jid, seen = self.add(self.tone("fine.wav")), []

        def convert(source, dest, *_):
            seen.append(read_json(self.store.dir(jid) / "job.json").get("prepare_tries"))
            raise ValueError("a damaged file")
        with mock.patch.object(jobs, "convert", convert):
            self.runner().recover()
            self.until(lambda: self.store.get(jid)["status"] == "failed", "not failed")
            self.until(lambda: self.store.get(jid)["prepare_tries"] is None, "a file that can't be read is no crash")
        self.assertEqual(seen, [1])
        self.assertIn("could not read the recording: a damaged file", self.store.get(jid)["error"])

    def test_nothing_is_read_when_the_count_cannot_be_written(self):
        jid, real = self.add(self.tone("fine.wav")), jobs.write_json

        def write(path, data):
            if data.get("prepare_tries"):  # as on Windows, when another program keeps the file open
                raise PermissionError("denied")
            real(path, data)
        with mock.patch.object(jobs, "convert") as convert, mock.patch.object(jobs, "write_json", write):
            self.runner().recover()
            self.until(lambda: self.store.get(jid)["status"] == "failed", "not failed")
        convert.assert_not_called()

    def test_closing_the_app_is_not_a_crash(self):
        for before in (None, 1):
            with self.subTest(before=before):
                jid = self.add(self.tone("fine.wav"), prepare_tries=before)
                reading, go = threading.Event(), threading.Event()
                self.addCleanup(go.set)
                waiting = self.add(self.tone("fine.wav"))
                with mock.patch.object(jobs, "convert", lambda *a: (reading.set(), go.wait(30))):
                    runner = self.runner()
                    runner.submit(jid)
                    runner.submit(waiting)
                    self.assertTrue(reading.wait(20))
                    self.assertEqual(self.store.get(jid)["prepare_tries"], (before or 0) + 1)
                    runner.shutdown()
                    self.assertEqual(self.store.get(jid)["prepare_tries"], before)
                    go.set()
                    time.sleep(0.2)
                self.assertFalse(self.store.get(waiting).get("prepare_tries"), "nothing more is started")

    def test_the_models_are_stopped_when_the_count_cannot_be_written(self):
        jid, reading, go = self.add(self.tone("fine.wav")), threading.Event(), threading.Event()
        self.addCleanup(go.set)
        with mock.patch.object(jobs, "convert", lambda *a: (reading.set(), go.wait(30))):
            runner = self.runner()
            runner.submit(jid)
            self.assertTrue(reading.wait(20))
            runner.procs["another"] = "its process"
            with mock.patch.object(jobs, "write_json", side_effect=OSError("disk full")), \
                    mock.patch.object(engines, "stop") as stop:
                runner.shutdown()
            runner.procs.clear()
            stop.assert_called_once_with("its process")

    def test_try_again_while_it_waits_takes_its_count_out(self):
        first, again = self.add(self.tone("fine.wav")), self.add(self.tone("fine.wav"), prepare_tries=1)
        runner, reading, go = self.runner(), threading.Event(), threading.Event()
        self.addCleanup(go.set)

        def read_first():
            with runner.reading(first, "prepare_tries"):
                reading.set()
                go.wait(20)
        seen = []

        def read_again():
            with runner.reading(again, "prepare_tries"):
                seen.append(self.store.get(again)["prepare_tries"])
        threads = [threading.Thread(target=f, daemon=True) for f in (read_first, read_again)]
        threads[0].start()
        self.assertTrue(reading.wait(20))
        threads[1].start()
        time.sleep(0.2)
        self.assertEqual(seen, [], "it waits to be read alone")
        self.store.update(again, prepare_tries=None)
        go.set()
        for t in threads:
            t.join(20)
        self.assertEqual(seen, [1], "not 2: the old try doesn't come back")

    def test_a_start_that_finds_its_port_taken_is_not_a_crash(self):
        jid, go = self.add(self.tone("fine.wav")), threading.Event()
        self.addCleanup(go.set)
        with socket.create_server(("127.0.0.1", 0)) as taken, mock.patch.object(App, "probe_gpu"), \
                mock.patch.object(jobs, "convert", lambda *a: go.wait(30)):
            with self.assertRaises(OSError):
                make_server(Config(home=self.home), port=taken.getsockname()[1])
            time.sleep(0.3)  # nor does the job start after it
            self.assertFalse(self.store.get(jid).get("prepare_tries"))

    def test_a_job_the_app_died_on_is_read_alone(self):
        now_reading, together, lock = [], [], threading.Lock()

        def reads(*_):
            with lock:
                now_reading.append(1)
                together.append(len(now_reading))
            time.sleep(0.3)
            with lock:
                now_reading.pop()
            raise ValueError("enough")
        tone = self.tone("fine.wav")
        videos = [self.add(tone, status="done", stage=None, video_prep={"done": None, "total": 1.0}, video_tries=n)
                  for n in (1, None)]
        for n in (1, None):
            self.add(tone, prepare_tries=n)
        with mock.patch.object(jobs, "convert", reads), mock.patch.object(video, "make", reads):
            runner = self.runner()
            runner.recover()
            self.until(lambda: len(together) == 4 and not runner.videos, "not all read")
        self.assertEqual(together[:3], [1, 1, 1], "a job with a count is never next to another")
        self.assertIn("ValueError", self.store.get(videos[1])["video_skipped"])

    def test_joining_a_youtube_download_counts_too(self):
        jid, seen = self.add(source_url="https://www.youtube.com/watch?v=jNQXAC9IVRw", youtube_id="jNQXAC9IVRw"), []

        def download(cfg, job, folder, on_progress, cancelled, joining):
            seen.append(self.store.get(jid).get("prepare_tries"))
            with joining():
                seen.append(self.store.get(jid)["prepare_tries"])
            raise youtube.YouTubeError("enough")
        with mock.patch.object(youtube, "download", download):
            self.runner().recover()
            self.until(lambda: self.store.get(jid)["status"] == "failed", "not failed")
        self.assertEqual(seen, [None, 1], "the download itself isn't a crash risk, and may take long")


class ByHand(InAFolder):
    """Try again on the page of a job that was given up."""

    def setUp(self):
        super().setUp()
        with mock.patch.object(App, "probe_gpu"):
            self.server, self.app = make_server(Config(home=self.home), port=0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.app.cfg.save_key("elevenlabs", "key")
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.app.runner.shutdown)

    def again(self, jid, **body):
        req = urllib.request.Request(f"http://127.0.0.1:{self.server.server_address[1]}/api/jobs/{jid}/rerun",
                                     data=json.dumps(body).encode(), method="POST",
                                     headers={"X-Sedjem": "1", "X-Sedjem-Token": self.app.session.secret,
                                              "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_it_is_read_again_with_new_tries(self):
        jid = self.add(self.tone("fine.wav"), upload=True, prepare_tries=2)
        self.app.runner.recover()
        self.assertEqual(self.store.get(jid)["status"], "failed")
        seen, real = [], jobs.convert

        def convert(source, dest, *rest):
            seen.append(self.store.get(jid)["prepare_tries"])
            real(source, dest, *rest)
        with mock.patch.object(jobs, "convert", convert), \
                mock.patch.object(engines, "run_hosted", return_value={"lines": []}):
            status, job = self.again(jid, model="elevenlabs", confirm_upload=True)
            self.assertEqual((status, job.get("id")), (201, jid), job)
            end = time.time() + 20
            while self.store.get(jid)["status"] != "done" and time.time() < end:
                time.sleep(0.02)
        job = self.store.get(jid)
        self.assertEqual((job["status"], job["error"], seen), ("done", None, [1]))

    def finished(self, *ids):
        end = time.time() + 20
        while time.time() < end and any(self.store.get(i)["status"] in jobs.ACTIVE for i in ids):
            time.sleep(0.02)

    def test_cancelled_while_it_waits_and_tried_again_it_runs_once(self):
        ids = [self.add(self.tone(f"{n}.wav"), upload=True) for n in ("first", "second", "third")]
        gates, real, runner = {i: threading.Event() for i in ids}, jobs.convert, self.app.runner
        for g in gates.values():
            self.addCleanup(g.set)

        def convert(source, dest, *rest):
            gates[source.parent.name].wait(20)
            real(source, dest, *rest)
        with mock.patch.object(jobs, "convert", convert), \
                mock.patch.object(engines, "run_hosted", return_value={"lines": []}) as hosted:
            for i in ids:
                runner.submit(i)
            runner.cancel(ids[1])
            self.assertEqual(self.again(ids[1], model="elevenlabs", confirm_upload=True)[0], 201)
            gates[ids[0]].set()
            gates[ids[1]].set()
            self.finished(*ids[:2])
            self.assertEqual(self.store.get(ids[1])["status"], "done")
            gates[ids[2]].set()
            self.finished(*ids)
            time.sleep(0.3)  # (a second run would start here, from the second place in the queue)
            self.finished(*ids)
        self.assertEqual([self.store.get(i)["status"] for i in ids], ["done"] * 3)
        self.assertEqual(hosted.call_count, 3, "one run for each recording")

    def test_a_download_cancelled_while_it_waits_and_tried_again_is_downloaded_once(self):
        link = {"source_url": "https://www.youtube.com/watch?v=jNQXAC9IVRw", "youtube_id": "jNQXAC9IVRw"}
        ids, go, seen = [self.add(**link) for _ in range(2)], threading.Event(), []
        self.addCleanup(go.set)

        def download(cfg, job, folder, on_progress, cancelled, joining):
            seen.append(job["id"])
            go.wait(20)
            shutil.copy(self.home / "fine.wav", folder / "source.wav")
            return {"source_name": "fine.wav"}
        self.tone("fine.wav")
        with mock.patch.object(youtube, "download", download), \
                mock.patch.object(engines, "run_hosted", return_value={"lines": []}) as hosted:
            for i in ids:
                self.app.runner.submit(i)
            self.app.runner.cancel(ids[1])
            self.assertEqual(self.again(ids[1], model="elevenlabs", confirm_upload=True)[0], 201)
            go.set()
            self.finished(*ids)
            time.sleep(0.3)
            self.finished(*ids)
        self.assertEqual((seen, hosted.call_count), (ids, 2))

    def test_a_recording_that_is_gone_is_refused(self):
        jid = self.add(self.home / "moved.wav", status="failed", stage=None)
        self.assertEqual(self.again(jid, model="elevenlabs", confirm_upload=True)[0], 409)

    def test_it_can_go_to_the_paired_computer_again_or_run_here_instead(self):
        there = {"remote": {"id": "c1", "name": "Tower"}, "kind": "remote"}
        jid = self.add(self.tone("fine.wav"), status="failed", stage=None, finished=now(),
                       **{**there, "model": "their-model"})
        found = {"id": "c1", "name": "Tower", "consented": True}, {"id": "their-model", "title": "Theirs"}, \
            {**there, "model_title": "Theirs"}
        with mock.patch.object(self.app.runner, "submit") as submit:
            with mock.patch.object(self.app.remote, "computer", return_value=found[0]), \
                    mock.patch.object(self.app.remote, "listed_model", return_value=found[1]):
                self.assertEqual(self.again(jid, run_on="c1")[0], 201)
            job = self.store.get(jid)
            self.assertEqual((job["kind"], job["remote"], job["model_title"]), ("remote", there["remote"], "Theirs"))
            self.store.update(jid, status="failed")
            self.assertEqual(self.again(jid, model="elevenlabs", confirm_upload=True)[0], 201)
        job = self.store.get(jid)
        self.assertEqual((job["kind"], job["remote"], job["model"]), ("hosted", None, "elevenlabs"))
        self.assertEqual(submit.call_count, 2)


if __name__ == "__main__":
    unittest.main()
