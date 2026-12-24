"""Tests for exporting many transcripts at once (#9, app/exports.py): the file names, a course's lectures numbered in
a folder of their own, a name used twice, one combined file in text, Markdown or JSON, POST /api/export with a zip,
the files as JSON or one combined file, what it refuses, and the desktop window's save and folder.
Run: .venv/bin/python -m unittest tests.test_exports -v
"""
import io
import json
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import desktop, exports  # noqa: E402
from app.config import Config  # noqa: E402
from app.server import attachment, make_server  # noqa: E402

LINES = [{"start": 0.0, "end": 2.5, "speaker": "S1", "text": "Good morning, let's start."},
         {"start": 2.5, "end": 5.0, "speaker": "S2", "text": "The login bug is fixed."}]
M = " (Cohere Transcribe Arabic)"  # the model's title after every name
COURSE = {"id": "PLpython", "title": "Python for beginners", "count": 3, "url": "https://www.youtube.com/playlist?list=PLpython"}
IDS = {"meeting": "20261019-100000-a001", "again": "20261019-100000-a002", "lec1": "20261019-110000-c001",
       "lec2": "20261019-110000-c002", "running": "20261019-120000-d001", "other": "20261019-130000-e001"}


def make(storage, jid, title, lines=LINES, **fields):
    folder = Path(storage) / "jobs" / jid
    folder.mkdir(parents=True)
    job = {"id": jid, "title": title, "created": "2026-10-19T10:00:00+03:00", "model": "cohere",
           "model_title": "Cohere Transcribe Arabic", "kind": "local", "status": "done", "audio_s": 5.0,
           "options": {"speakers": "auto", "language": "ar"}, "speaker_names": {"S1": "Mona"}, **fields}
    (folder / "job.json").write_text(json.dumps(job), encoding="utf-8")
    if lines is not None:
        (folder / "transcript.json").write_text(json.dumps({"lines": lines, "edited": False}), encoding="utf-8")


def fill(storage):
    make(storage, IDS["meeting"], "Sprint planning")
    make(storage, IDS["again"], "Sprint planning")  # the same title: another transcript of the recording
    make(storage, IDS["lec1"], "Variables", course={**COURSE, "index": 1})
    make(storage, IDS["lec2"], "Loops", course={**COURSE, "index": 2})
    make(storage, IDS["running"], "Not done yet", lines=None, status="running")
    make(storage, IDS["other"], "Lecture elsewhere", course={**COURSE, "id": "PLother", "title": "Other course", "index": 1})


class Files(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="sedjem-exports-"))
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.server, self.app = make_server(Config(home=self.home), port=0)
        self.addCleanup(self.server.server_close)
        fill(self.app.cfg.storage)
        self.store = self.app.store

    def chosen(self, *keys):
        return exports.chosen(self.store, [IDS[k] for k in keys])

    def test_names_folders_and_order(self):
        found = exports.files(self.chosen("lec2", "meeting", "lec1", "again"), "txt")
        self.assertEqual([p for p, *_ in found], [f"Python for beginners/02-Loops{M}.txt", f"Sprint planning{M}.txt",
                                                  f"Python for beginners/01-Variables{M}.txt", f"Sprint planning{M}-2.txt"])
        self.assertIn("Mona", found[1][1])
        self.assertIn("The login bug is fixed.", found[1][1])

    def test_only_those_with_a_transcript_each_once(self):
        jobs = self.chosen("meeting", "running", "meeting")
        self.assertEqual([j["id"] for j, _ in jobs], [IDS["meeting"]])
        with self.assertRaises(KeyError):
            exports.chosen(self.store, ["20200101-000000-0000"])

    def test_one_combined_file(self):
        jobs = self.chosen("meeting", "lec1")
        as_json = json.loads(exports.combined(jobs, "json"))
        self.assertEqual([x["title"] for x in as_json], ["Sprint planning", "Variables"])
        md = exports.combined(jobs, "md")
        self.assertLess(md.index("# Sprint planning"), md.index("# Variables"))
        self.assertIn("\n---\n", md)
        self.assertEqual(exports.combined(jobs, "txt").count(exports.RULE), 1)

    def test_names_windows_reserves_and_long_courses(self):
        storage = self.app.cfg.storage
        make(storage, "20261020-100000-f001", "CON")
        make(storage, "20261020-100000-f002", "nul", course={**COURSE, "id": "PLaux", "title": "Aux", "count": 120, "index": 7})
        jobs = exports.chosen(self.store, ["20261020-100000-f001", "20261020-100000-f002"])
        self.assertEqual([p for p, *_ in exports.files(jobs, "txt")], [f"CON_{M}.txt", f"Aux_/007-nul_{M}.txt"])
        self.assertEqual(exports.name(jobs[1:]), "Aux_")

    def test_the_name_of_a_zip(self):
        self.assertEqual(exports.name(self.chosen("lec1", "lec2")), "Python for beginners")
        self.assertEqual(exports.name(self.chosen("lec1", "other")), "sedjem-transcripts")
        self.assertEqual(exports.name(self.chosen("lec1", "meeting")), "sedjem-transcripts")

    def folder_course(self, key, title, name, index, model="Cohere Transcribe Arabic", **fields):
        """A lecture of a folder course whose recordings are in self.home / "Lectures"."""
        folder = self.home / "Lectures"
        folder.mkdir(exist_ok=True)
        course = {"id": "folder-" + "a" * 20, "title": "Lectures", "count": 3, "local": "folder", "path": str(folder), "index": index}
        make(self.app.cfg.storage, key, title, course=course, source_name=name, model_title=model, **fields)
        return key

    def test_a_folder_course_into_a_folder_is_flat_and_named_like_its_recordings(self):
        a = self.folder_course("20261021-100000-b001", "Renamed by the user", "Lecture 1.mp4", 1)
        b = self.folder_course("20261021-100000-b002", "Second", "Lecture 2.mkv", 2, model="Whisper")
        jobs = exports.chosen(self.store, [a, b])
        self.assertEqual([(p, o) for p, _, o in exports.files(jobs, "srt", beside=True)],
                         [("Lecture 1.srt", "Lecture 1 (Cohere Transcribe Arabic).srt"),
                          ("Lecture 2.srt", "Lecture 2 (Whisper).srt")],
                         "flat, the recording's own name; with the model when that one is taken in the folder")
        self.assertEqual([(p, o) for p, _, o in exports.files(jobs, "srt")],
                         [("Lectures/01-Renamed by the user (Cohere Transcribe Arabic).srt", None),
                          ("Lectures/02-Second (Whisper).srt", None)], "a zip keeps the course folder and the numbers")
        other = self.chosen("lec1")
        self.assertEqual([p for p, *_ in exports.files(other, "srt", beside=True)],
                         [f"Python for beginners/01-Variables{M}.srt"], "other courses keep the folder and the numbers")

    def test_two_models_of_one_recording_have_two_names_and_the_same_model_twice_gets_a_number(self):
        a = self.folder_course("20261021-100000-b001", "Lecture 1", "Lecture 1.mp4", 1)
        b = self.folder_course("20261021-100000-b002", "Lecture 1", "Lecture 1.mp4", 1, model="Whisper")
        c = self.folder_course("20261021-100000-b003", "Lecture 1", "Lecture 1.mp4", 1, model="Whisper")
        found = exports.files(exports.chosen(self.store, [a, b, c]), "txt", beside=True)
        self.assertEqual([(p, o) for p, _, o in found], [("Lecture 1.txt", f"Lecture 1{M}.txt"),
                                                         ("Lecture 1 (Whisper).txt", None),
                                                         ("Lecture 1 (Whisper)-2.txt", None)])
        out = self.home / "Lectures"
        (out / "Lecture 1.txt").write_text("the user's own", encoding="utf-8")
        self.assertEqual(exports.write(out, found), (3, 1))
        self.assertEqual(sorted(p.name for p in out.iterdir()),
                         ["Lecture 1 (Cohere Transcribe Arabic).txt", "Lecture 1 (Whisper)-2.txt",
                          "Lecture 1 (Whisper).txt", "Lecture 1.txt"])
        self.assertEqual((out / "Lecture 1.txt").read_text(encoding="utf-8"), "the user's own")

    def test_lectures_of_two_folder_courses_keep_their_subfolders(self):
        a = self.folder_course("20261021-100000-b001", "One", "Lecture 1.mp4", 1)
        make(self.app.cfg.storage, "20261021-100000-b009", "Other one", source_name="Lecture 1.mp4",
             course={"id": "folder-" + "e" * 20, "title": "Other", "count": 1, "local": "folder", "path": "/x", "index": 1})
        found = exports.files(exports.chosen(self.store, [a, "20261021-100000-b009"]), "srt", beside=True)
        self.assertEqual([(p, o) for p, _, o in found],
                         [(f"Lectures/01-One{M}.srt", None), (f"Other/01-Other one{M}.srt", None)], "no two courses in one folder")
        plain = exports.files(exports.chosen(self.store, [a, IDS["meeting"]]), "srt", beside=True)
        self.assertEqual([p for p, *_ in plain], ["Lecture 1.srt", f"Sprint planning{M}.srt"], "one folder course: flat")

    def test_a_long_recording_name_stays_exact(self):
        own = "ب" * 120  # 240 bytes: past the 150 of a title
        a = self.folder_course("20261021-100000-b001", "Long", own + ".mp4", 1)
        (path, _, other), = exports.files(exports.chosen(self.store, [a]), "json", beside=True)
        self.assertEqual(path, own + ".json", "the exact name, under 255 bytes with the extension")
        self.assertEqual(other, "ب" * 75 + f"{M}.json", "the other name is cut as a title is")
        self.assertEqual(exports.recording({"course": {"local": "folder"}, "source_name": "ب" * 130 + ".mp4"}), "ب" * 124,
                         "at most 249 bytes")
        longest = exports.safe(exports.recording({"course": {"local": "folder"}, "source_name": "con." + "a" * 300 + ".mp4"}))
        self.assertEqual(len(f"{longest}.json".encode()), 255, "with the _ of a reserved name: still within 255 bytes")

    def test_a_folder_course_lecture_whose_recording_name_is_not_kept_has_its_title(self):
        a = self.folder_course("20261021-100000-b001", "Week 1", "", 1)
        self.assertEqual([(p, o) for p, _, o in exports.files(exports.chosen(self.store, [a]), "srt", beside=True)],
                         [(f"Week 1{M}.srt", None)])

    def test_the_model_is_the_job_title_else_its_id_and_the_name_stays_valid(self):
        make(self.app.cfg.storage, "20261021-110000-d001", "Plain", model_title=None, model="whisper-medium")
        make(self.app.cfg.storage, "20261021-110000-d002", "Captions", model="youtube-captions", kind="captions",
             model_title="YouTube captions (made by people)")
        make(self.app.cfg.storage, "20261021-110000-d003", "Odd", model_title='Mo<d>el: "x"/y\\z|? * . ')
        names = [p for p, *_ in exports.files(exports.chosen(self.store, ["20261021-110000-d00" + str(n) for n in (1, 2, 3)]),
                                              "txt")]
        self.assertEqual(names, ["Plain (whisper-medium).txt", "Captions (YouTube captions).txt",
                                 "Odd (Mo d el x y z).txt"], "YouTube captions say so as their model")
        self.assertEqual(exports.stem({"title": "My title", "model_title": "M"}, tag="v2"), "My title v2 (M)")
        self.assertEqual(exports.stem({"title": "My title"}), "My title", "no model at all: no brackets")
        self.assertEqual(exports.stem({"title": " ..", "model": "m"}), "transcript (m)", "nothing left of the title")
        self.assertEqual(exports.stem({"title": "Week 1"}, "Lecture 1"), "Lecture 1", "another title")

    def test_a_name_is_valid_on_windows_macos_and_linux(self):
        self.assertEqual(exports.clean(".hidden. "), "hidden", "no dot or space at either end")
        self.assertEqual(exports.clean("a\tb\u00a0c\ufeffd\x85e\n"), "a b c d e", "one space between words")
        self.assertEqual(exports.clean('a<b>c:d"e/f\\g|h?i*j\x00k\x1fl\x7fm'), "a b c d e f g h i j k l m")
        self.assertEqual(exports.clean("a" * 300), "a" * 150, "at most 150 bytes")
        self.assertEqual(exports.clean("ب" * 100), "ب" * 75, "two bytes each in UTF-8: cut between two letters")
        self.assertEqual(exports.clean("ab" + "😀" * 50, 7), "ab😀", "a four-byte character is kept whole or left out")
        self.assertEqual(exports.clean("a" * 148 + " .x"), "a" * 148, "no dot or space at the end after the cut")
        longest = exports.stem({"title": "ب" * 500, "model_title": "م" * 500}, tag="v99999") + "-99.json"
        self.assertLess(len(longest.encode("utf-8")), 255, "under the 255 bytes file systems allow")
        self.assertEqual(exports.stem({"title": "con", "model_title": "M"}), "con_ (M)", "a name Windows reserves")
        self.assertEqual(exports.stem({"title": "Con. Law 101", "model_title": "Whisper"}), "Con_. Law 101 (Whisper)",
                         "before a dot it is the device too: _ goes after the reserved part")
        self.assertEqual([exports.safe(n) for n in ("NUL.tar.gz", "lpt9", "COM¹", "com١", "Console", "con 1", "CON .x",
                                                     "Aux . notes")],
                         ["NUL_.tar.gz", "lpt9_", "COM¹_", "com١", "Console", "con 1", "CON_ .x", "Aux_ . notes"],
                         "ASCII and superscript digits only, as Windows has, and as the page's pattern")

    def test_the_ascii_name_of_a_download_is_never_empty(self):
        self.assertIn('filename="transcript.zip"', attachment("محاضرات الفصل", "zip"), "a course in Arabic letters")
        self.assertIn('filename="transcript (Whisper).srt"', attachment("درس (Whisper)", "srt", "درس"))
        self.assertIn('filename="Week 1.zip"', attachment("Week 1", "zip"))
        self.assertIn('filename="2.zip"', attachment("دورة.2", "zip"), "no dot at the start: that would hide the file")

    def test_the_folder_of_the_recordings(self):
        a = self.folder_course("20261021-100000-b001", "One", "Lecture 1.mp4", 1)
        b = self.folder_course("20261021-100000-b002", "Two", "Lecture 2.mp4", 2)
        jobs = [j for j, _ in exports.chosen(self.store, [a, b])]
        self.assertEqual(exports.folder_of(jobs), str(self.home / "Lectures"))
        self.assertEqual(exports.folder_of(jobs[:1]), str(self.home / "Lectures"))
        self.assertIsNone(exports.folder_of(jobs + [j for j, _ in self.chosen("lec1")]), "a lecture of another course")
        self.assertIsNone(exports.folder_of([j for j, _ in self.chosen("meeting")]), "not a lecture")
        self.assertIsNone(exports.folder_of([j for j, _ in self.chosen("lec1")]), "a playlist's lecture")
        self.assertIsNone(exports.folder_of([]))
        shutil.rmtree(self.home / "Lectures")
        self.assertIsNone(exports.folder_of(jobs), "the folder is gone")

    def test_write_never_replaces_a_file(self):
        out = self.home / "out"
        out.mkdir()
        (out / "A.srt").write_text("mine", encoding="utf-8")
        (out / "A-2.srt").write_text("mine too", encoding="utf-8")
        self.assertEqual(exports.write(out, [("A.srt", "new", None), ("B.srt", "b", None), ("sub/A.srt", "s", None)]), (3, 1))
        self.assertEqual((out / "A.srt").read_text(encoding="utf-8"), "mine")
        self.assertEqual((out / "A-2.srt").read_text(encoding="utf-8"), "mine too")
        self.assertEqual((out / "A-3.srt").read_text(encoding="utf-8"), "new", "-2 was taken too")
        self.assertEqual(exports.write(out, [("A.srt", "again", None)]), (1, 1))
        self.assertEqual((out / "A-4.srt").read_text(encoding="utf-8"), "again")

    def test_write_takes_the_other_name_then_numbers_it(self):
        out = self.home / "out"
        out.mkdir()
        (out / "L.srt").write_text("mine", encoding="utf-8")
        self.assertEqual(exports.write(out, [("L.srt", "1", "L (M).srt"), ("K.srt", "2", "K (M).srt")]), (2, 1))
        self.assertEqual(((out / "L (M).srt").read_text(encoding="utf-8"), (out / "K.srt").read_text(encoding="utf-8")),
                         ("1", "2"), "the other name only when the first is taken")
        self.assertEqual(exports.write(out, [("L.srt", "3", "L (M).srt")]), (1, 1))
        self.assertEqual((out / "L (M)-2.srt").read_text(encoding="utf-8"), "3")
        plain, other = exports.names(out / "a.txt"), exports.names(out / "a.txt", "a (M).txt")
        self.assertEqual([next(plain).name for _ in range(3)], ["a.txt", "a-2.txt", "a-3.txt"])
        self.assertEqual([next(other).name for _ in range(4)], ["a.txt", "a (M).txt", "a (M)-2.txt", "a (M)-3.txt"])

    def test_write_stays_inside_the_folder(self):
        out = self.home / "out"
        self.assertEqual(exports.write(out, [("a/b.txt", "x", None), ("c.txt", "y", None)]), (2, 0))
        self.assertEqual((out / "a" / "b.txt").read_text(encoding="utf-8"), "x")
        with self.assertRaises(ValueError):
            exports.write(out, [("../escape.txt", "z", None)])
        self.assertFalse((self.home / "escape.txt").exists())


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = Path(tempfile.mkdtemp(prefix="sedjem-exports-api-"))
        cls.server, cls.app = make_server(Config(home=cls.home), port=0)
        fill(cls.app.cfg.storage)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        shutil.rmtree(cls.home, ignore_errors=True)

    def post(self, body):
        req = urllib.request.Request(self.base + "/api/export", method="POST", data=json.dumps(body).encode(),
                                     headers={"X-Sedjem": "1", "X-Sedjem-Token": self.app.session.secret,
                                              "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def test_a_zip(self):
        status, headers, body = self.post({"ids": [IDS["lec1"], IDS["lec2"]], "format": "srt"})
        self.assertEqual((status, headers["Content-Type"]), (200, "application/zip"))
        self.assertIn('filename="Python for beginners.zip"', headers["Content-Disposition"])
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            self.assertEqual(z.namelist(), [f"Python for beginners/01-Variables{M}.srt", f"Python for beginners/02-Loops{M}.srt"])
            self.assertIn("00:00:02,500 --> 00:00:05,000", z.read(z.namelist()[0]).decode())

    def get(self, jid, fmt):
        req = urllib.request.Request(f"{self.base}/api/jobs/{jid}/export/{fmt}", headers={"X-Sedjem-Token": self.app.session.secret})
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.headers["Content-Disposition"]

    def test_a_single_export_is_named_with_its_model(self):
        self.assertEqual(self.get(IDS["meeting"], "srt"),
                         "attachment; filename=\"Sprint planning (Cohere Transcribe Arabic).srt\"; "
                         "filename*=UTF-8''Sprint%20planning%20%28Cohere%20Transcribe%20Arabic%29.srt")
        make(self.app.cfg.storage, "20261023-100000-a001", "اجتماع الفريق")
        header = self.get("20261023-100000-a001", "txt")
        self.assertIn('filename="transcript (Cohere Transcribe Arabic).txt"', header, "Arabic title: transcript in ASCII")
        self.assertIn("%D8%A7%D8%AC%D8%AA%D9%85%D8%A7%D8%B9%20%D8%A7%D9%84%D9%81%D8%B1%D9%8A%D9%82%20%28Cohere%20"
                      "Transcribe%20Arabic%29.txt", header, "and the title itself in UTF-8")
        make(self.app.cfg.storage, "20261023-100000-a002", "Captions", model="youtube-captions", kind="captions",
             model_title="YouTube captions (made by people)")
        self.assertIn('filename="Captions (YouTube captions).vtt"', self.get("20261023-100000-a002", "vtt"))
        make(self.app.cfg.storage, "20261023-100000-a003", 'Week 1: "Intro" / basics?')
        self.assertIn("filename*=UTF-8''Week%201%20Intro%20basics%20%28Cohere%20Transcribe%20Arabic%29.txt",
                      self.get("20261023-100000-a003", "txt"), "what Windows refuses is left out")

    def test_the_files_for_a_folder(self):
        status, _, body = self.post({"ids": [IDS["meeting"], IDS["running"]], "format": "md", "as": "files"})
        self.assertEqual(status, 200)
        files = json.loads(body)["files"]
        self.assertEqual([(f["path"], f["other"]) for f in files], [(f"Sprint planning{M}.md", None)])
        self.assertTrue(files[0]["text"].startswith("# Sprint planning"))

    def test_one_combined_file(self):
        status, headers, body = self.post({"ids": [IDS["meeting"], IDS["lec1"]], "format": "json", "combined": True})
        self.assertEqual(status, 200)
        self.assertIn('filename="sedjem-transcripts.json"', headers["Content-Disposition"])
        self.assertEqual(len(json.loads(body)), 2)

    def test_what_it_refuses(self):
        for body, status in (({"ids": [IDS["meeting"]], "format": "srt", "combined": True}, 400),
                             ({"ids": [IDS["meeting"]], "format": "docx"}, 400),
                             ({"ids": [], "format": "txt"}, 400),
                             ({"ids": ["../../etc"], "format": "txt"}, 400),
                             ({"ids": IDS["meeting"], "format": "txt"}, 400),
                             ({"ids": ["20200101-000000-0000"], "format": "txt"}, 404),
                             ({"ids": [IDS["running"]], "format": "txt"}, 400)):
            with self.subTest(body=body):
                self.assertEqual(self.post(body)[0], status)


class Desktop(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="sedjem-exports-desktop-"))
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.server, self.app = make_server(Config(home=self.home), port=0)
        self.addCleanup(self.server.server_close)
        fill(self.app.cfg.storage)
        self.api = desktop.Api(self.app)
        self.api._window = mock.Mock()
        self.api._dialog = lambda kind: kind

    def test_save_many_writes_the_zip_or_the_combined_file(self):
        target = self.home / "picked.zip"
        self.api._window.create_file_dialog.return_value = [str(target)]
        self.assertEqual(self.api.save_many([IDS["lec1"], IDS["lec2"]], "txt"), str(target))
        self.assertEqual(self.api._window.create_file_dialog.call_args.kwargs, {"save_filename": "Python for beginners.zip"})
        with zipfile.ZipFile(target) as z:
            self.assertEqual(len(z.namelist()), 2)
        one = self.home / "all.md"
        self.api._window.create_file_dialog.return_value = [str(one)]
        self.api.save_many([IDS["meeting"], IDS["lec1"]], "md", True)
        self.assertIn("# Variables", one.read_text(encoding="utf-8"))

    def test_export_folder_writes_a_file_each(self):
        out = self.home / "folder"
        out.mkdir()
        self.api._window.create_file_dialog.return_value = [str(out)]
        self.assertEqual(self.api.export_folder([IDS["meeting"], IDS["lec1"]], "vtt"), {"folder": str(out), "count": 2, "renamed": 0})
        self.assertEqual(self.api._window.create_file_dialog.call_args.args, ("FOLDER",))
        self.assertEqual(self.api._window.create_file_dialog.call_args.kwargs, {}, "no starting folder for these")
        self.assertTrue((out / "Python for beginners" / f"01-Variables{M}.vtt").is_file())
        self.assertTrue((out / f"Sprint planning{M}.vtt").is_file())

    def lectures(self):
        folder = self.home / "Lectures"
        folder.mkdir()
        course = {"id": "folder-" + "b" * 20, "title": "Lectures", "count": 2, "local": "folder", "path": str(folder)}
        for n, key in enumerate(("f001", "f002"), 1):
            make(self.app.cfg.storage, f"20261022-100000-{key}", f"Title {n}", course={**course, "index": n},
                 source_name=f"Lecture {n}.mp4")
        return folder, [f"20261022-100000-f00{n}" for n in (1, 2)]

    def test_the_dialogs_of_a_folder_course_open_in_its_recordings_folder(self):
        folder, ids = self.lectures()
        dialog = self.api._window.create_file_dialog
        dialog.return_value = [str(self.home / "picked.zip")]
        self.api.save_many(ids, "txt")
        self.assertEqual(dialog.call_args.kwargs["directory"], str(folder))
        self.api.save_many([ids[0], IDS["meeting"]], "txt")
        self.assertNotIn("directory", dialog.call_args.kwargs, "not all of one folder course")
        dialog.return_value = [str(self.home / "one.srt")]
        self.assertTrue(self.api.save_export(ids[0], "srt"))
        self.assertEqual(dialog.call_args.kwargs, {"save_filename": f"Title 1{M}.srt", "directory": str(folder)})
        self.api.save_export(IDS["meeting"], "srt")
        self.assertEqual(dialog.call_args.kwargs, {"save_filename": f"Sprint planning{M}.srt"}, "other: as before")
        dialog.return_value = [str(self.home)]
        self.api.export_folder(ids, "srt")
        self.assertEqual(dialog.call_args.kwargs, {"directory": str(folder)})
        self.assertEqual(dialog.call_args.args, ("FOLDER",))

    def test_into_a_folder_beside_the_recordings_never_replaces(self):
        folder, ids = self.lectures()
        dialog = self.api._window.create_file_dialog
        dialog.return_value = [str(folder)]
        (folder / "Lecture 1.srt").write_text("older subtitles", encoding="utf-8")
        self.assertEqual(self.api.export_folder(ids, "srt"), {"folder": str(folder), "count": 2, "renamed": 1})
        self.assertEqual((folder / "Lecture 1.srt").read_text(encoding="utf-8"), "older subtitles")
        self.assertIn("-->", (folder / f"Lecture 1{M}.srt").read_text(encoding="utf-8"), "taken: with the model")
        self.assertIn("-->", (folder / "Lecture 2.srt").read_text(encoding="utf-8"), "free: the recording's own name")
        self.assertEqual(sorted(p.name for p in folder.iterdir()),
                         [f"Lecture 1{M}.srt", "Lecture 1.srt", "Lecture 2.srt"], "flat: no subfolder")
        self.assertEqual(self.api.export_folder(ids, "srt"), {"folder": str(folder), "count": 2, "renamed": 2})
        self.assertEqual(sorted(p.name for p in folder.iterdir()),
                         [f"Lecture 1{M}-2.srt", f"Lecture 1{M}.srt", "Lecture 1.srt", f"Lecture 2{M}.srt", "Lecture 2.srt"],
                         "the second time: the model's name, then -2")

    def test_a_version_keeps_its_tag_in_the_desktop_name(self):
        dialog = self.api._window.create_file_dialog
        dialog.return_value = [str(self.home / "v.txt")]
        self.api.save_export(IDS["meeting"], "txt", 0)
        self.assertEqual(dialog.call_args.kwargs["save_filename"], f"Sprint planning v0{M}.txt")

    def test_nothing_picked_or_nothing_to_export(self):
        self.api._window.create_file_dialog.return_value = None
        self.assertIsNone(self.api.export_folder([IDS["meeting"]], "txt"))
        self.assertIsNone(self.api.save_many([IDS["meeting"]], "txt"))
        self.assertIsNone(self.api.export_folder([IDS["running"]], "txt"))
        self.assertIsNone(self.api.save_many(["20200101-000000-0000"], "txt"))
        self.assertIsNone(self.api.save_many([IDS["meeting"]], "docx"))


if __name__ == "__main__":
    unittest.main()
