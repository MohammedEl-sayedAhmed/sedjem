"""Tests for what assistants may see and do over MCP (app/assistants.py): the two switches and hiding one by one,
the switches that let them act (off until turned on, and only a real true turns one on), the folders they may
transcribe files from and the check of a file's path (on Windows, with nothing contacted for a path on another
computer), the settings' checks, the access log (kept short, never failing a request), and the connection snippets.
Run: .venv/bin/python -m unittest discover -s tests -v
"""
import contextlib
import json
import ntpath
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import assistants  # noqa: E402
from app.config import Config  # noqa: E402

MEETING = {"id": "20261019-100000-aaaa", "title": "Sprint planning"}
LECTURE = {"id": "20261019-110000-bbbb", "title": "Intro", "youtube_id": "vidpython01",
           "course": {"id": "PLcourse", "title": "Python", "index": 1, "count": 3}}
VIDEO = {"id": "20261019-120000-cccc", "title": "A talk", "youtube_id": "vidalone001"}

# Paths on another computer, or named as a device, in every way Windows takes them. No test looks at one for real, and
# no computer can have a name in .invalid.
FAR = (r"\\far.invalid\share\a.mp3", "//far.invalid/share/a.mp3", r"/\far.invalid/share\a.mp3",
       r"\\FAR.INVALID\Share\a.mp3", r"\\far.invalid@8080\DavWWWRoot\a.mp3", r"\\far.invalid",
       r"\\?\UNC\far.invalid\share\a.mp3", r"\\?\unc\far.invalid\share\a.mp3", "//?/UNC/far.invalid/share/a.mp3",
       r"\\.\UNC\far.invalid\share\a.mp3", r"\??\UNC\far.invalid\share\a.mp3", "/??/UNC/far.invalid/share/a.mp3",
       r"\x\..\??\UNC\far.invalid\share\a.mp3", r"\\?\GLOBALROOT\Device\Mup\far.invalid\share\a.mp3",
       r"\\?\C:\far.invalid\a.mp3", r"\\.\C:\far.invalid\a.mp3", r"\??\C:\far.invalid\a.mp3")


class Windows:
    """In the place of os in app/assistants.py: the paths of Windows, on any system. What only reads a path's text is
    ntpath's own. What would look at the disk is made up: it knows the files given, with Z: as the share \\\\nas\\music,
    and notes in looked every path it was asked about."""
    sep = "\\"

    def __init__(self, *files):
        self.files, self.looked, self.path = files, [], self

    def __getattr__(self, name):
        return getattr(ntpath if hasattr(ntpath, name) else os, name)

    def realpath(self, path):
        self.looked.append(path)
        path = ntpath.normpath(path)
        return r"\\nas\music" + path[2:] if path[:2] == "Z:" else path

    def isfile(self, path):
        self.looked.append(path)
        return path in self.files

    def isdir(self, path):
        self.looked.append(path)
        return any(f.startswith(path.rstrip("\\") + "\\") for f in self.files)

    def exists(self, path):
        return self.isfile(path) or self.isdir(path)


class Visibility(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="sedjem-assistants-"))
        self.cfg = Config(home=self.home)

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def seen(self):
        return [j["title"] for j in (MEETING, LECTURE, VIDEO) if assistants.visible(self.cfg, j)]

    def test_everything_is_visible_by_default(self):
        self.assertEqual(self.seen(), ["Sprint planning", "Intro", "A talk"])

    def test_saving_is_off_until_turned_on(self):
        self.assertEqual((self.cfg.settings()["mcp_write"], assistants.writes(self.cfg)), (False, False))
        self.cfg.save_settings(mcp_write=True)
        self.assertTrue(assistants.writes(self.cfg))
        self.assertTrue(assistants.writes(None, {"mcp_write": True}), "from settings read once")
        self.cfg.settings_path.write_text(json.dumps({"mcp_write": "yes"}), encoding="utf-8")  # changed by hand
        self.assertFalse(assistants.writes(self.cfg), "only a real true turns it on")

    def test_the_two_switches(self):
        self.cfg.save_settings(mcp_recordings=False)
        self.assertEqual(self.seen(), ["Intro", "A talk"], "a YouTube video on its own counts with the courses")
        self.cfg.save_settings(mcp_recordings=True, mcp_courses=False)
        self.assertEqual(self.seen(), ["Sprint planning"])

    def test_hiding_a_transcription_or_a_course(self):
        assistants.set_hidden(self.cfg, f"job:{MEETING['id']}", True)
        self.assertEqual(self.seen(), ["Intro", "A talk"])
        assistants.set_hidden(self.cfg, "course:PLcourse", True)
        self.assertEqual(self.seen(), ["A talk"], "every lecture of the course, new ones too")
        assistants.set_hidden(self.cfg, f"job:{MEETING['id']}", False)
        assistants.set_hidden(self.cfg, f"job:{MEETING['id']}", False)  # showing twice is harmless
        self.assertEqual(self.seen(), ["Sprint planning", "A talk"])
        self.assertEqual(self.cfg.setting("mcp_hidden"), ["course:PLcourse"])

    def test_a_bad_entry_saved_by_hand_does_not_block_changes(self):
        self.cfg.settings_path.parent.mkdir(parents=True, exist_ok=True)
        self.cfg.settings_path.write_text(json.dumps({"mcp_hidden": ["job:../x", 7, "course:PLcourse"]}), encoding="utf-8")
        assistants.set_hidden(self.cfg, f"job:{MEETING['id']}", True)
        self.assertEqual(self.cfg.setting("mcp_hidden"), ["course:PLcourse", f"job:{MEETING['id']}"])
        self.cfg.settings_path.write_text(json.dumps({"mcp_hidden": "not a list"}), encoding="utf-8")
        assistants.set_hidden(self.cfg, "course:PLcourse", True)
        self.assertEqual(self.cfg.setting("mcp_hidden"), ["course:PLcourse"])

    def test_a_broken_hidden_setting_hides_nothing_instead_of_failing(self):
        for broken in (7, "job:x", {"job": 1}, [None, 3]):
            self.cfg.settings_path.parent.mkdir(parents=True, exist_ok=True)
            self.cfg.settings_path.write_text(json.dumps({"mcp_hidden": broken}), encoding="utf-8")
            self.assertEqual(self.seen(), ["Sprint planning", "Intro", "A talk"], broken)

    def test_one_settings_read_for_many_jobs(self):
        s = self.cfg.settings()
        with mock.patch.object(self.cfg, "settings", side_effect=AssertionError("read again")):
            self.assertTrue(assistants.visible(self.cfg, MEETING, s))

    def test_bad_values_are_refused(self):
        for key in ("job:../../etc", "course:", "job:20261019-100000-AAAA", "meeting:x", "", None, "course:a b"):
            with self.assertRaises(ValueError, msg=key):
                assistants.set_hidden(self.cfg, key, True)
        for value in ("job:20261019-100000-aaaa", ["job:x"], [1], {"job": 1}):
            with self.assertRaises(ValueError):
                self.cfg.save_settings(mcp_hidden=value)
        for key in ("mcp_courses", "mcp_recordings", "mcp_write", "mcp_links", "mcp_files", "mcp_hosted"):
            for value in ("yes", 1, None):
                with self.assertRaises(ValueError, msg=(key, value)):
                    self.cfg.save_settings(**{key: value})
        self.assertEqual(self.cfg.settings()["mcp_hidden"], [])

    def test_acting_is_off_until_turned_on(self):
        s = self.cfg.settings()
        self.assertEqual([f(self.cfg) for f in (assistants.links, assistants.files, assistants.hosted, assistants.starts_jobs)],
                         [False] * 4)
        self.assertEqual(s["mcp_folders"], [])
        self.cfg.save_settings(mcp_files=True)
        self.assertEqual((assistants.files(self.cfg), assistants.starts_jobs(self.cfg), assistants.links(self.cfg)),
                         (True, True, False))
        self.cfg.save_settings(mcp_files=False, mcp_hosted=True)
        self.assertFalse(assistants.starts_jobs(self.cfg), "hosted models alone start nothing")
        self.cfg.settings_path.write_text(json.dumps({"mcp_links": "yes", "mcp_files": 1, "mcp_hosted": "true"}),
                                          encoding="utf-8")  # changed by hand
        self.assertEqual([f(self.cfg) for f in (assistants.links, assistants.files, assistants.hosted)], [False] * 3,
                         "only a real true turns one on")

    def test_the_path_of_a_file_an_assistant_asks_for(self):
        allowed, other = self.home / "music", self.home / "music-other"
        for folder in (allowed, other):
            folder.mkdir()
            (folder / "talk.mp3").write_bytes(b"(a recording)")
        (allowed / "TALK.WAV").write_bytes(b"(a recording)")
        settings = {"mcp_folders": [str(allowed), "relative/folder", 5, str(self.home / "gone")]}
        self.assertEqual(assistants.folders(settings), [os.path.realpath(allowed)], "only folders that are there")
        self.assertEqual(assistants.recording_path(str(allowed / "talk.mp3"), settings), os.path.realpath(allowed / "talk.mp3"))
        self.assertEqual(assistants.recording_path(str(allowed / "TALK.WAV"), settings), os.path.realpath(allowed / "TALK.WAV"),
                         "an extension in capitals")
        for path in (other / "talk.mp3", allowed / ".." / "music-other" / "talk.mp3", allowed, self.home):
            with self.assertRaises(assistants.Refused, msg=str(path)):
                assistants.recording_path(str(path), settings)
        for bad in (None, "", "talk.mp3", str(allowed / "a\0b.mp3"), 7):
            with self.assertRaises(assistants.Refused, msg=repr(bad)):
                assistants.recording_path(bad, settings)
        with self.assertRaises(assistants.Refused):
            assistants.recording_path(str(allowed / "talk.mp3"), {"mcp_folders": "not a list"})

    def test_a_path_on_another_computer_is_refused_before_anything_looks_at_it(self):
        windows = Windows(r"C:\Lectures\a.mp3", r"\\nas\music\a.mp3")
        near = (r"\\nas\other\far.mp3", r"\\nas2\music\far.mp3", r"\\nas\music\..\..\..\far\x\a.mp3")
        with mock.patch.object(assistants, "os", windows):
            for folder, paths in (("C:\\Lectures", (*FAR, *near)), ("Z:\\", (*FAR, *near[:2]))):
                settings = {"mcp_folders": [folder]}
                allowed = assistants.folders(settings)
                self.assertEqual(len(allowed), 1, folder)
                with self.assertRaises(assistants.Refused) as e:
                    assistants.recording_path(r"C:\Other\a.mp3", settings)
                same = str(e.exception)
                for path in paths:
                    with self.subTest(folder=folder, path=path):
                        windows.looked.clear()
                        with self.assertRaises(assistants.Refused) as e:
                            assistants.recording_path(path, settings)
                        self.assertEqual(windows.looked, [folder, allowed[0]], "only the allowed folder was looked at")
                        self.assertEqual(str(e.exception), same.replace(r"C:\Other\a.mp3", path), "as any path outside")

    def test_a_share_the_user_allowed_still_works(self):
        share = r"\\nas\music\Talks\a.mp3"
        with mock.patch.object(assistants, "os", Windows(share, r"C:\Lectures\a.mp3", r"\\?\C:\Long\a.mp3")):
            for folder in (r"\\nas\music\Talks", "\\\\nas\\music\\", "//nas/music/Talks", "Z:\\", r"Z:\Talks"):
                settings = {"mcp_folders": ["C:\\Lectures", folder]}
                for path in (share, "//nas/music/Talks/a.mp3", r"Z:\Talks\a.mp3"):
                    self.assertEqual(assistants.recording_path(path, settings), share, (folder, path))
                self.assertEqual(assistants.recording_path("C:/Lectures/a.mp3", settings), r"C:\Lectures\a.mp3", folder)
            self.assertEqual(assistants.recording_path(r"\\?\C:\Long\a.mp3", {"mcp_folders": [r"\\?\C:\Long"]}),
                             r"\\?\C:\Long\a.mp3", "a folder that the user wrote as a device path")
            self.assertFalse(assistants._elsewhere(r"\\NAS\Music\a.mp3", [r"\\nas\music\Talks"]), "in capitals")

    def test_this_systems_own_functions_are_never_asked_about_another_computer(self):
        """The same with a real folder and the real os.path (on Windows, Windows' own rules for a path's text)."""
        folder, looked = self.home / "music", []
        folder.mkdir()
        (folder / "talk.mp3").write_bytes(b"(a recording)")
        settings = {"mcp_folders": [str(folder)]}

        def guarded(real):
            def look(path, *args, **kwargs):
                if "far.invalid" in os.fspath(path).lower():  # noted, and never passed on
                    looked.append(path)
                    return path
                return real(path, *args, **kwargs)
            return look
        with contextlib.ExitStack() as patches:
            for name in ("realpath", "exists", "isfile", "isdir"):
                patches.enter_context(mock.patch.object(os.path, name, guarded(getattr(os.path, name))))
            for path in FAR:
                if os.name != "nt" and path.startswith("/"):
                    continue  # a path on this computer, on any system but Windows
                with self.assertRaises(assistants.Refused, msg=path):
                    assistants.recording_path(path, settings)
            found = assistants.recording_path(str(folder / "talk.mp3"), settings)
        self.assertEqual(looked, [])
        self.assertEqual(found, os.path.realpath(folder / "talk.mp3"))

    def test_the_folders_setting_is_checked(self):
        folder = str(self.home / "music")
        self.assertEqual(self.cfg.save_settings(mcp_folders=[folder])["mcp_folders"], [folder],
                         "a folder that isn't there yet can be saved: it allows nothing until it is")
        for value in ("music", [folder, folder], ["music"], [None], [""], [folder + " "], [folder + "\0"],
                      [str(self.home / ("x" * 1000))], [str(self.home / f"f{i}") for i in range(assistants.MAX_FOLDERS + 1)]):
            with self.assertRaises(ValueError, msg=repr(value)[:80]):
                self.cfg.save_settings(mcp_folders=value)
        self.assertEqual(self.cfg.settings()["mcp_folders"], [folder])

    def test_a_folder_written_with_the_home_folder(self):
        you = str(self.home / "you")
        with mock.patch.dict(os.environ, {"HOME": you, "USERPROFILE": you}):  # (USERPROFILE on Windows)
            lectures = os.path.join(you, "Lectures")
            saved = self.cfg.save_settings(mcp_folders=["~/Lectures", "~"])["mcp_folders"]
            self.assertEqual(saved, [lectures, you], "saved as the full path")
            self.assertEqual(self.cfg.settings()["mcp_folders"], [lectures, you])
            with self.assertRaises(ValueError) as e:
                self.cfg.save_settings(mcp_folders=["~/Lectures", lectures])
            self.assertEqual(str(e.exception), f"{lectures} is listed already", "the same folder written in full")
            for relative in ("Lectures", os.path.join("music", "talks")):
                with self.assertRaises(ValueError, msg=relative) as e:
                    self.cfg.save_settings(mcp_folders=[lectures, relative])
                self.assertEqual(str(e.exception), f"give the folder's full path, such as {lectures}, not {relative}")
        self.assertEqual(self.cfg.settings()["mcp_folders"], [lectures, you], "unchanged")

    def test_an_entry_changed_by_hand_does_not_block_hiding(self):
        for bad in (["job:../../etc", 5, f"job:{MEETING['id']}"], "job:x", 7):
            saved = json.loads(self.cfg.settings_path.read_text(encoding="utf-8")) if self.cfg.settings_path.exists() else {}
            self.cfg.settings_path.parent.mkdir(parents=True, exist_ok=True)
            self.cfg.settings_path.write_text(json.dumps({**saved, "mcp_hidden": bad}), encoding="utf-8")
            assistants.set_hidden(self.cfg, "course:PLcourse", True)
            kept = [f"job:{MEETING['id']}"] if isinstance(bad, list) else []
            self.assertEqual(self.cfg.setting("mcp_hidden"), kept + ["course:PLcourse"], bad)


class Log(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="sedjem-assistants-"))
        self.cfg = Config(home=self.home)

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def test_a_saved_version_is_logged_with_its_number(self):
        assistants.log(self.cfg, "Claude Desktop 1.2", "save_version", "Saved version 3 of Intro", ["20261019-110000-bbbb"], 3)
        assistants.log(self.cfg, "Cursor", "search", "loops", version=True)  # (not a number: left out)
        saved, other = assistants.read_log(self.cfg)[1], assistants.read_log(self.cfg)[0]
        self.assertEqual((saved["action"], saved["version"]), ("save_version", 3))
        self.assertNotIn("version", other)

    def test_newest_first(self):
        assistants.log(self.cfg, "Claude Desktop 1.2", "search", "tokenizers", ["20261019-110000-bbbb"])
        assistants.log(self.cfg, "Cursor", "get_transcript", "Intro 00:00-10:00")
        got = assistants.read_log(self.cfg)
        self.assertEqual([(e["client"], e["action"]) for e in got], [("Cursor", "get_transcript"), ("Claude Desktop 1.2", "search")])
        self.assertEqual(got[1]["ids"], ["20261019-110000-bbbb"])
        self.assertEqual(assistants.read_log(self.cfg, limit=1)[0]["action"], "get_transcript")

    def test_kept_short_and_never_failing(self):
        with mock.patch.object(assistants, "LOG_KEEP", 5), mock.patch.object(assistants, "LOG_TRIM_AT", 8):
            for i in range(20):
                assistants.log(self.cfg, "c", "search", f"q{i}")
        lines = assistants.log_path(self.cfg).read_text(encoding="utf-8").splitlines()
        self.assertLessEqual(len(lines), 8)
        self.assertEqual(json.loads(lines[-1])["detail"], "q19")
        with open(assistants.log_path(self.cfg), "a", encoding="utf-8") as f:
            f.write('{"half an entry\n')
        self.assertEqual(assistants.read_log(self.cfg)[0]["detail"], "q19", "a broken line is skipped")
        with mock.patch("builtins.open", side_effect=PermissionError("read-only disk")):
            assistants.log(self.cfg, "c", "search")  # no exception
        assistants.clear_log(self.cfg)
        self.assertEqual(assistants.read_log(self.cfg), [])


class Snippets(unittest.TestCase):
    def test_each_assistant_gets_a_working_configuration(self):
        cfg = Config(home=ROOT)
        got = {s["client"]: s for s in assistants.snippets(cfg)}
        self.assertEqual(list(got), ["Claude Desktop", "Claude Code", "Cursor", "VS Code"])
        command, args, env = assistants.launch(cfg)
        for client in ("Claude Desktop", "Cursor"):
            server = json.loads(got[client]["text"])["mcpServers"]["sedjem"]
            self.assertEqual((server["command"], server["args"]), (command, args))
        vscode = json.loads(got["VS Code"]["text"])["servers"]["sedjem"]
        self.assertEqual(vscode["type"], "stdio")
        line = got["Claude Code"]["text"]
        self.assertTrue(line.startswith("claude mcp add --scope user sedjem"))
        self.assertIn(" -- ", line)
        self.assertEqual({c: s["remove"] for c, s in got.items() if "remove" in s},
                         {"Claude Code": "claude mcp remove --scope user sedjem"}, "it refuses a name that it has already")
        if not assistants.FROZEN:
            self.assertEqual(args, ["-P", "-m", "app.mcp"])
            self.assertEqual(env["PYTHONPATH"], str(ROOT))

    def test_from_source_on_windows_the_console_python(self):
        folder = Path(tempfile.mkdtemp(prefix="sedjem-assistants-"))
        try:
            for name in ("python.exe", "pythonw.exe"):
                (folder / name).write_bytes(b"")
            # app.cmd starts Sedjem with pythonw.exe; the MCP server needs the streams of python.exe
            self.assertEqual(assistants.console_python(str(folder / "pythonw.exe")), str(folder / "python.exe"))
            self.assertEqual(assistants.console_python(str(folder / "python.exe")), str(folder / "python.exe"))
            (folder / "python.exe").unlink()
            self.assertEqual(assistants.console_python(str(folder / "pythonw.exe")), str(folder / "pythonw.exe"),
                             "kept when there is no python.exe beside it")
            self.assertEqual(assistants.console_python("/usr/bin/python3"), "/usr/bin/python3")
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def test_another_data_folder_is_passed_on(self):
        home = Path(tempfile.mkdtemp(prefix="sedjem-assistants-"))
        try:
            _, _, env = assistants.launch(Config(home=home))
            self.assertEqual(env["SEDJEM_HOME"], str(home))
        finally:
            shutil.rmtree(home, ignore_errors=True)

    def test_the_configuration_over_http(self):
        url = "http://127.0.0.1:8767/mcp"
        got = {s["client"]: s for s in assistants.http_snippets(url)}
        self.assertEqual(list(got), ["Claude Code", "Cursor", "VS Code"], "Claude Desktop can't connect to an address")
        self.assertEqual(set(got["Cursor"]), set(assistants.snippets(Config(home=ROOT))[0]), "the same fields as over stdio")
        quote = '"' if os.name == "nt" else "'"
        self.assertEqual(got["Claude Code"]["text"], f"claude mcp add --transport http --scope user sedjem {url} "
                                                     f"--header {quote}Authorization: Bearer <token>{quote}")
        self.assertEqual(json.loads(got["Cursor"]["text"]), {"mcpServers": {"sedjem": {
            "url": url, "headers": {"Authorization": "Bearer <token>"}}}})
        vscode = json.loads(got["VS Code"]["text"])
        self.assertEqual(vscode["servers"], {"sedjem": {
            "type": "http", "url": url, "headers": {"Authorization": "Bearer ${input:sedjem-token}"}}})
        self.assertEqual([(i["type"], i["id"], i["password"]) for i in vscode["inputs"]], [("promptString", "sedjem-token", True)])
        self.assertEqual([got[c]["text"].count("<token>") for c in got], [1, 1, 0], "VS Code asks for it")
        self.assertEqual([got[c].get("remove") for c in got], ["claude mcp remove --scope user sedjem", None, None])


if __name__ == "__main__":
    unittest.main()
