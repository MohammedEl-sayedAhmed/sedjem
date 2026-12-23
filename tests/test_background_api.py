"""Tests for what the server gives the desktop app in the tray (#155): the four settings, the status's "background"
(None in a browser and with --server, an object for a desktop start), the start-up entry that follows its setting
with the error when it can't be written, the question of the tray's Quit, which waits for a page to take it, POST
/api/show, with which a second start has the running copy show its window, and the ends of jobs, which reach the
usage counts and every listener. The start-up entry here is a stand-in: no test writes the real one.
Run: .venv/bin/python -m unittest tests.test_background_api -v
"""
import collections
import json
import shutil
import sys
import tempfile
import threading
import types
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import server  # noqa: E402
from app.config import Config  # noqa: E402
from app.startup import StartupError  # noqa: E402

KEYS = {"start_at_sign_in": False, "notifications": True, "close_to_tray": True, "tray_notice_shown": False}


class Entry:
    """A start-up entry in memory, with the two calls the server uses. fail: the reason it can't be changed."""

    def __init__(self, on=False):
        self.on, self.fail, self.calls = on, None, []

    def exists(self):
        return self.on

    def apply(self, on):
        self.calls.append(on)
        if self.fail:
            raise StartupError(self.fail)
        self.on = on


class Settings(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="sedjem-background-"))
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.cfg = Config(home=self.home)

    def test_the_defaults(self):
        self.assertEqual({k: self.cfg.settings()[k] for k in KEYS}, KEYS)

    def test_each_is_saved_and_kept_across_restarts(self):
        for key, default in KEYS.items():
            with self.subTest(key=key):
                self.assertIs(self.cfg.save_settings(**{key: not default})[key], not default)
                self.assertIs(Config(home=self.home).setting(key), not default)
                self.assertIs(self.cfg.save_settings(**{key: default})[key], default)

    def test_only_true_or_false(self):
        for key in KEYS:
            for bad in (None, 1, 0, "on", "true", [], {}):
                with self.subTest(key=key, bad=bad):
                    with self.assertRaises(ValueError) as refused:
                        self.cfg.save_settings(**{key: bad})
                    self.assertIn(key, str(refused.exception))
        self.assertEqual(self.cfg.saved_settings(), {})


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = Path(tempfile.mkdtemp(prefix="sedjem-background-api-"))
        cls.server, cls.app = server.make_server(Config(home=cls.home), port=0)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        shutil.rmtree(cls.home, ignore_errors=True)

    def setUp(self):
        self.app.background = self.app.startup = self.app.quit_asked = self.app.on_show = None
        self.app.job_listeners.clear()
        self.app.cfg.save_settings(**KEYS)

    def new_job(self, **extra):
        job = self.app.runner.new_job(title="Lecture 3", source_name="l3.wav", model_id="whisper-medium", options={},
                                      **extra)
        self.addCleanup(self.app.runner.store.delete, job["id"])
        return job

    def desktop(self, tray=True, entry=None):
        """As a desktop start leaves the app: its controller, of which the server reads `tray`, and the entry."""
        self.app.background = types.SimpleNamespace(tray=tray)
        self.app.startup = entry or Entry()
        return self.app.startup

    def call(self, method, path, body=None):
        req = urllib.request.Request(self.base + path, method=method,
                                     headers={"X-Sedjem": "1", "X-Sedjem-Token": self.app.session.secret,
                                              "Content-Type": "application/json"},
                                     data=None if body is None else json.dumps(body).encode())
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def test_the_list_says_how_many_jobs_for_other_computers_run(self):
        """For the page's question to quit. They themselves are never in the list."""
        self.assertEqual(self.call("GET", "/api/jobs")[1]["served"], 0)
        for n, status in enumerate(("running", "preparing", "done")):
            job = self.new_job(served={"client": "c1", "name": "laptop"})
            self.app.served.update(job["id"], status=status)
        status, answer = self.call("GET", "/api/jobs")
        self.assertEqual((status, answer["served"], answer["jobs"]), (200, 2, []))

    # ---- the status ------------------------------------------------------------------------------
    def test_a_browser_and_server_only_have_no_background(self):
        status, st = self.call("GET", "/api/status")
        self.assertEqual(status, 200)
        self.assertIn("background", st)
        self.assertIsNone(st["background"])
        self.assertEqual({k: st["settings"][k] for k in KEYS}, KEYS)
        self.app.desktop = True  # --server is a desktop start too, but one without a controller
        try:
            self.assertIsNone(self.call("GET", "/api/status")[1]["background"])
        finally:
            self.app.desktop = False

    def test_a_desktop_start_says_whether_a_tray_and_the_entry_exist(self):
        for tray in (True, False):
            for on in (True, False):
                with self.subTest(tray=tray, on=on):
                    self.desktop(tray, Entry(on))
                    self.assertEqual(self.call("GET", "/api/status")[1]["background"],
                                     {"tray": tray, "start_at_sign_in": on, "quit_question": False})

    def test_the_entry_and_the_setting_are_told_apart(self):
        """The user deleted the autostart file by hand: the setting still says on, the entry is gone."""
        self.desktop(entry=Entry(False))
        self.app.cfg.save_settings(start_at_sign_in=True)
        st = self.call("GET", "/api/status")[1]
        self.assertEqual((st["settings"]["start_at_sign_in"], st["background"]["start_at_sign_in"]), (True, False))

    # ---- the settings ----------------------------------------------------------------------------
    def test_the_switches_are_saved(self):
        self.desktop()
        status, st = self.call("POST", "/api/settings", {"notifications": False, "close_to_tray": False})
        self.assertEqual(status, 200, st)
        self.assertEqual((st["settings"]["notifications"], st["settings"]["close_to_tray"]), (False, False))
        for key in KEYS:
            with self.subTest(key=key):
                status, body = self.call("POST", "/api/settings", {key: "yes"})
                self.assertEqual(status, 400)
                self.assertIn(key, body["error"])

    def test_the_entry_follows_the_setting(self):
        entry = self.desktop()
        status, st = self.call("POST", "/api/settings", {"start_at_sign_in": True})
        self.assertEqual(status, 200, st)
        self.assertEqual((st["settings"]["start_at_sign_in"], st["background"]["start_at_sign_in"]), (True, True))
        status, st = self.call("POST", "/api/settings", {"start_at_sign_in": False})
        self.assertEqual((st["settings"]["start_at_sign_in"], st["background"]["start_at_sign_in"]), (False, False))
        self.assertEqual(entry.calls, [True, False])
        self.call("POST", "/api/settings", {"notifications": False})  # another setting leaves the entry alone
        self.assertEqual(entry.calls, [True, False])

    def test_an_entry_that_cant_be_written_leaves_the_setting_off(self):
        entry = self.desktop()
        entry.fail = "the folder for start-up entries can't be written"
        status, body = self.call("POST", "/api/settings", {"start_at_sign_in": True, "notifications": False})
        self.assertEqual(status, 500)
        self.assertEqual(body, {"error": "Couldn't turn on start at sign-in: the folder for start-up entries can't be "
                                         "written", "setting": "start_at_sign_in"})
        st = self.call("GET", "/api/status")[1]
        self.assertEqual((st["settings"]["start_at_sign_in"], st["background"]["start_at_sign_in"]), (False, False))
        self.assertIs(st["settings"]["notifications"], False)  # the other settings of the request are saved

    def test_an_entry_that_cant_be_removed_leaves_the_setting_on(self):
        entry = self.desktop(entry=Entry(True))
        self.app.cfg.save_settings(start_at_sign_in=True)
        entry.fail = "the entry is read-only"
        status, body = self.call("POST", "/api/settings", {"start_at_sign_in": False})
        self.assertEqual((status, body["setting"]), (500, "start_at_sign_in"))
        self.assertTrue(body["error"].startswith("Couldn't turn off start at sign-in: "))
        st = self.call("GET", "/api/status")[1]
        self.assertEqual((st["settings"]["start_at_sign_in"], st["background"]["start_at_sign_in"]), (True, True))

    def test_a_bad_value_never_reaches_the_entry(self):
        entry = self.desktop()
        self.assertEqual(self.call("POST", "/api/settings", {"start_at_sign_in": "yes"})[0], 400)
        self.assertEqual(self.call("POST", "/api/settings", {"start_at_sign_in": True, "threads": -1})[0], 400)
        self.assertEqual(entry.calls, [])

    def test_only_a_desktop_start_turns_it_on(self):
        status, body = self.call("POST", "/api/settings", {"start_at_sign_in": True})
        self.assertEqual(status, 400)
        self.assertIn("only the desktop app", body["error"])
        self.assertIs(self.app.cfg.setting("start_at_sign_in"), False)
        self.assertEqual(self.call("POST", "/api/settings", {"start_at_sign_in": False})[0], 200)

    # ---- the question of the tray's Quit ---------------------------------------------------------
    def test_no_question_waits_by_itself(self):
        self.desktop()
        self.assertIs(self.call("GET", "/api/jobs")[1]["quit_question"], False)
        self.assertEqual(self.call("POST", "/api/quit/question", {}), (200, {"ask": False}))

    def test_the_question_waits_until_one_page_takes_it(self):
        self.desktop()
        self.app.ask_quit()
        self.assertIs(self.call("GET", "/api/jobs")[1]["quit_question"], True)
        self.assertIs(self.call("GET", "/api/status")[1]["background"]["quit_question"], True)
        self.assertIs(self.call("GET", "/api/jobs")[1]["quit_question"], True, "reading it doesn't take it")
        self.assertEqual(self.call("POST", "/api/quit/question", {}), (200, {"ask": True}))
        self.assertEqual(self.call("POST", "/api/quit/question", {}), (200, {"ask": False}), "a second window")
        self.assertIs(self.call("GET", "/api/jobs")[1]["quit_question"], False)
        self.assertIs(self.call("GET", "/api/status")[1]["background"]["quit_question"], False)

    def test_a_question_no_page_took_is_forgotten(self):
        self.desktop()
        with mock.patch.object(server.time, "monotonic", return_value=1000.0):
            self.app.ask_quit()
            self.assertIs(self.app.quit_question(), True)
        with mock.patch.object(server.time, "monotonic", return_value=1000.0 + server.QUIT_QUESTION_S - 1):
            self.assertIs(self.app.quit_question(), True)
        with mock.patch.object(server.time, "monotonic", return_value=1000.0 + server.QUIT_QUESTION_S):
            self.assertIs(self.app.quit_question(), False)
            self.assertIs(self.app.take_quit_question(), False)

    def test_taking_the_question_quits_nothing(self):
        self.desktop()
        self.app.ask_quit()
        with mock.patch.object(self.app, "quit") as quit_app:
            self.call("POST", "/api/quit/question", {})
        quit_app.assert_not_called()

    # ---- showing the window ----------------------------------------------------------------------
    def test_show_asks_the_desktop_app_for_its_window(self):
        asked = []
        self.app.on_show = lambda job: asked.append(job) or True
        self.assertEqual(self.call("POST", "/api/show", {}), (200, {"shown": True}))
        job = self.new_job()
        self.assertEqual(self.call("POST", "/api/show", {"job": job["id"]}), (200, {"shown": True}))
        self.assertEqual(asked, [None, job["id"]])

    def test_show_says_when_no_window_came(self):
        """In a browser and with --server nothing can show one, and a browser tab can't be seen: the second start
        then opens a window itself."""
        self.assertEqual(self.call("POST", "/api/show", {}), (200, {"shown": False}))
        self.app.on_show = lambda job: False
        self.assertEqual(self.call("POST", "/api/show", {}), (200, {"shown": False}))

    def test_show_takes_only_a_transcription_of_the_library(self):
        asked = []
        self.app.on_show = lambda job: asked.append(job) or True
        self.assertEqual(self.call("POST", "/api/show", {"job": "20200101-000000-0000"})[0], 404)
        for bad in ("", "x", "../../etc", "https://evil.example/", 7, ["20200101-000000-0000"], {"id": 1}):
            with self.subTest(bad=bad):
                status, body = self.call("POST", "/api/show", {"job": bad})
                self.assertEqual((status, body["error"]), (400, "job must be a transcription's id"))
        served = self.new_job(served={"client": "0123456789ab", "name": "Laptop"})  # not in the library
        self.assertEqual(self.call("POST", "/api/show", {"job": served["id"]})[0], 404)
        self.assertEqual(asked, [])

    def test_show_needs_the_secret_and_the_header(self):
        self.app.on_show = lambda job: self.fail("shown to a stranger")
        for headers, status in (({"X-Sedjem": "1", "X-Sedjem-Token": "0" * 64}, 401), ({"X-Sedjem": "1"}, 401),
                                ({"X-Sedjem-Token": self.app.session.secret}, 403)):
            req = urllib.request.Request(self.base + "/api/show", method="POST", data=b"{}",
                                         headers={"Content-Type": "application/json", **headers})
            with self.subTest(headers=sorted(headers)), self.assertRaises(urllib.error.HTTPError) as refused:
                urllib.request.urlopen(req, timeout=30)
            self.assertEqual(refused.exception.code, status)

    # ---- the ends of jobs ------------------------------------------------------------------------
    def test_the_runner_tells_the_app_which_tells_the_usage_counts_and_every_listener(self):
        self.assertEqual(self.app.runner.on_end, self.app.job_ended)
        heard = []
        self.app.job_listeners.append(lambda job, lines, stage: 1 / 0)  # one that fails stops no other
        self.app.job_listeners.append(lambda job, lines, stage: heard.append((job["id"], lines, stage)))
        job, lines = self.new_job(), [{"speaker": "1", "text": "x"}]
        with mock.patch.object(self.app.usage, "job_ended") as counted:
            self.app.runner.ended(job["id"], lines)
            self.app.runner.ended(job["id"], None, "model")
        self.assertEqual(heard, [(job["id"], lines, None), (job["id"], None, "model")])
        self.assertEqual([c.args[1:] for c in counted.call_args_list], [(lines, None), (None, "model")])
        with mock.patch.object(self.app.usage, "job_ended", side_effect=RuntimeError("no disk")):
            self.app.runner.ended(job["id"], lines)  # nor do counts that fail
        self.assertEqual(len(heard), 3)

    def test_ends_before_anything_listens_are_kept_for_the_listener(self):
        """The runner starts with the app, before the tray can listen, and may give up a job at once."""
        first, second = self.new_job(), self.new_job()
        self.app.unheard = collections.deque(maxlen=50)  # as at a start
        self.addCleanup(setattr, self.app, "unheard", None)
        heard = []
        with mock.patch.object(self.app.usage, "job_ended") as counted:
            self.app.runner.ended(first["id"], None, "read")
            self.app.listen(lambda job, lines, stage: 1 / 0,  # one that fails stops no other
                            lambda job, lines, stage: heard.append((job["id"], stage)))
            self.assertEqual(heard, [(first["id"], "read")])
            self.app.runner.ended(second["id"], None, "model")
        self.assertEqual(heard, [(first["id"], "read"), (second["id"], "model")], "each once")
        self.assertEqual(counted.call_count, 2, "the usage counts hear at once, and never twice")
        self.assertIsNone(self.app.unheard, "nothing more is kept")

    def test_a_cancelled_job_reaches_the_listeners_once(self):
        heard = []
        self.app.job_listeners.append(lambda job, lines, stage: heard.append((job["id"], job["status"], stage)))
        job = self.new_job()
        self.app.runner.cancel(job["id"])
        self.app.runner.cancel(job["id"])
        self.assertEqual(heard, [(job["id"], "cancelled", "cancelled")])
        self.app.runner.cancelled.discard(job["id"])

    def test_a_job_run_for_another_computer_reaches_the_listeners(self):
        heard = []
        self.app.job_listeners.append(lambda job, lines, stage: heard.append((job["id"], job.get("served"), stage)))
        served = {"client": "0123456789ab", "name": "Laptop"}
        job = self.new_job(served=served)
        self.assertIsNone(self.app.store.get(job["id"]), "it is kept apart from the library")
        self.app.runner.ended(job["id"], [])
        self.app.runner.cancel(job["id"])
        self.assertEqual(heard, [(job["id"], served, None), (job["id"], served, "cancelled")])
        self.app.runner.cancelled.discard(job["id"])


if __name__ == "__main__":
    unittest.main()
